# setting create_main_cluster = false in postgresql-common will prevent the automativ
# creation of a postgres cluster when we install the database

include:
    - postgresql.sync

{% set postgres_version = pillar.get('postgresql', {}).get('version', '18') %}
{% set port = pillar.get('postgresql', {}).get('bind-port', '5432') %}
{% set ip = pillar.get('postgresql', {}).get(
              'bind-ip', grains['ip_interfaces'][pillar['ifassign']['internal']][pillar['ifassign'].get(
                  'internal-ip-index', 0
              )|int()]
            ) %}
{% set ssl_filenames = pillar.get('ssl', {}).get('filenames', {}) %}
{% set ssl_sources = pillar.get('ssl', {}).get('sources', {}) %}
{% set postgresql_ssl_configured = 'ssl' in pillar['postgresql'] or 'sslcert' in pillar['postgresql'] %}
{% set postgresql_ssl = pillar['postgresql'].get('ssl', pillar['postgresql'].get('sslcert', 'default')) %}
{% set postgresql_ssl_id = postgresql_ssl|replace('.', '-')|replace('_', '-')|replace(':', '-')|replace('/', '-') %}
{% set postgresql_sslcert = ssl_filenames[postgresql_ssl]['chain'] if postgresql_ssl in ssl_filenames
                            else pillar['postgresql'].get('sslcert', postgresql_ssl) %}
{% set postgresql_sslkey = ssl_filenames[postgresql_ssl]['key'] if postgresql_ssl in ssl_filenames
                           else pillar['postgresql'].get('sslkey', postgresql_ssl) %}


postgresql-apt-pin:
    file.managed:
        - name: /etc/apt/preferences.d/postgresql
        - source: salt://postgresql/apt-preferences/postgresql.jinja
        - template: jinja
        - context:
            postgres_version: {{postgres_version}}
        - user: root
        - group: root
        - mode: '0644'



postgresql-repo:
    pkgrepo.managed:
        - humanname: PostgreSQL official repos
        # PostgreSQL APT allows you to pin a version as a component
        - name: {{pillar["repos"]["postgresql"]}} {{postgres_version}}
        - file: /etc/apt/sources.list.d/postgresql.list
        - clean_file: True
        - key_url: salt://postgresql/postgresql_44A07FCC7D46ACCC4CF8.pgp.key
        - aptkey: False
        - require:
            - file: postgresql-apt-pin


postgresql-step1:
    pkg.installed:
        - name: postgresql-common
        - fromrepo: trixie-pgdg
        - require:
            - pkgrepo: postgresql-repo
        - install_recommends: False
    file.managed:
        - name: /etc/postgresql-common/createcluster.conf
        - source: salt://postgresql/createcluster.conf
        - require:
            - pkg: postgresql-step1


data-base-dir:
    file.directory:
        - name: /data/postgres
        - user: postgres
        - group: postgres
        - mode: '0750'
        - require:
            - data-mount


postgresql-step2:
    pkg.installed:
        - pkgs:
            - postgresql-{{postgres_version}}
            - postgresql-client-{{postgres_version}}
            - libpq5
        - install_recommends: False
        - fromrepo: trixie-pgdg
        - require:
            - postgresql-step1


data-cluster:
    cmd.run:
        - name: >
            /usr/bin/pg_createcluster -d /data/postgres/{{postgres_version}}/main --locale=en_US.utf-8 -e utf-8
            -p {{port}}
            {{postgres_version}} main
        - runas: root
        - unless: test -e /data/postgres/{{postgres_version}}/main
        - require:
            - postgresql-step2
            - data-base-dir


postgresql-hba-config:
    file.managed:
        - name: /etc/postgresql/{{postgres_version}}/main/{{pillar['postgresql']['hbafile']}}
        - source: salt://postgresql/pg_hba.jinja.conf
        - template: jinja
        - require:
            - cmd: data-cluster


data-cluster-config-base:
    file.append:
        - name: /etc/postgresql/{{postgres_version}}/main/postgresql.conf
        - text: |
            listen_addresses = '{{ip}}'
            max_wal_senders = 2  # minimum necessary for for hot backup without additional log shipping
            wal_keep_size = 128  # just as a precaution.
            wal_level = replica
            archive_mode = off  # we don't do log shipping, just hot backups, so we don't need archive_command
        - require:
            - cmd: data-cluster
        - require_in:
            - file: postgresql-hba-config


{% if postgresql_ssl_configured %}
data-cluster-config-sslcert:
    file.replace:
        - name: /etc/postgresql/{{postgres_version}}/main/postgresql.conf
        - pattern: ssl_cert_file = '/etc/ssl/certs/ssl-cert-snakeoil.pem'[^\n]*$
        - repl: ssl_cert_file = '{{postgresql_sslcert}}'
        - backup: False
        - require_in:
            - file: postgresql-hba-config
        - require:
            - file: data-cluster-config-base
            - cmd: require-ssl-certificates


data-cluster-config-sslkey:
    file.replace:
        - name: /etc/postgresql/{{postgres_version}}/main/postgresql.conf
        - pattern: ssl_key_file = '/etc/ssl/private/ssl-cert-snakeoil.key'[^\n]*$
        - repl: ssl_key_file = '{{postgresql_sslkey}}'
        - backup: False
        - require_in:
            - file: postgresql-hba-config
        - require:
              - file: data-cluster-config-base

# TLS 1.3 only: TLS 1.2 has no post-quantum key exchange, and ssl_ciphers only applies to TLS 1.2
data-cluster-config-sslminprotocol:
    file.replace:
        - name: /etc/postgresql/{{postgres_version}}/main/postgresql.conf
        - pattern: "^#?ssl_min_protocol_version\\s*=[^\n]*$"
        - repl: ssl_min_protocol_version = 'TLSv1.3'
        - append_if_not_found: True
        - backup: False
        - require_in:
            - file: postgresql-hba-config
        - require:
              - file: data-cluster-config-base

{% if postgres_version|int >= 18 %}
# Prefer hybrid post-quantum key exchange (needs OpenSSL 3.5+). "/" separates preference tiers, see
# haproxy/haproxy-external.jinja.cfg for details. ssl_groups was added in PostgreSQL 18.
data-cluster-config-sslgroups:
    file.replace:
        - name: /etc/postgresql/{{postgres_version}}/main/postgresql.conf
        - pattern: "^#?ssl_groups\\s*=[^\n]*$"
        - repl: ssl_groups = 'X25519MLKEM768:SecP384r1MLKEM1024/secp384r1/X25519'
        - append_if_not_found: True
        - backup: False
        - require_in:
            - file: postgresql-hba-config
        - require:
              - file: data-cluster-config-base
{% endif %}
{% endif %}

{% if pillar.get("ssl", {}).get("environment-rootca-cert", None) %}
# trust the installed per-environment CA to authenticate users for this database
# that were collected in the postgresql-hba-certusers-accumulator accumulator
data-cluster-config-ssl_client_ca:
    file.replace:
        - name: /etc/postgresql/{{postgres_version}}/main/postgresql.conf
        - pattern: "^#ssl_ca_file = ''[^\n]*$"
        - repl: ssl_ca_file = '{{pillar['ssl']['environment-rootca-cert']}}'
        - backup: False
        - require_in:
            # when pg_hba has sslcert users ssl_ca_cert must be set in postgresql.conf first
            - file: postgresql-hba-config
    {% if pillar.get('postgresql', {}).get('start-cluster', True) %}
        - watch_in:
            - service: data-cluster-service
    {% endif %}
        - require:
            - require-ssl-certificates
            - file: data-cluster-config-base
{% endif %}

{% if pillar.get('postgresql', {}).get('start-cluster', True) %}
data-cluster-service:
    service.running:
        - name: postgresql@{{postgres_version}}-main
        - sig: /usr/lib/postgresql/{{postgres_version}}/bin/postgres
        - enable: True
        - order: 15  # see ORDER.md
        - watch:
            - file: postgresql-hba-config
            - file: data-cluster-config-base
    {% if postgresql_ssl_configured %}
        {% for material in ['chain', 'key'] %}
            {% if ssl_sources.get(postgresql_ssl, {}).get(material) and salt['pillar.fetch'](ssl_sources[postgresql_ssl][material], None) %}
            - file: ssl-certificate-{{postgresql_ssl_id}}-{{material}}
            {% endif %}
        {% endfor %}
            - file: data-cluster-config-sslcert
            - file: data-cluster-config-sslkey
            - file: data-cluster-config-sslminprotocol
        {% if postgres_version|int >= 18 %}
            - file: data-cluster-config-sslgroups
        {% endif %}
    {% endif %}
        - require_in:
            - cmd: postgresql-sync
{% endif %}

postgresql-servicedef:
    file.managed:
        - name: /etc/consul/services.d/postgresql.json
        - source: salt://postgresql/consul/postgresql.jinja.json
        - mode: '0644'
        - template: jinja
        - context:
            ip: {{ip}}
            port: {{port}}
        - require:
            - file: consul-service-dir
        - require_in:
            - cmd: postgresql-sync
{% if pillar.get('postgresql', {}).get('start-cluster', True) %}
            - service: data-cluster-service
{% endif %}


postgresql-in{{port}}-recv-ip4:
    nftables.append:
        - table: saltshaker
        - chain: input
        - jump: accept
        - family: ip4
        - proto: tcp
        - source: '0/0'
        - if: {{pillar['ifassign']['internal']}}
        - destination: {{ip}}
        - dport: {{port}}
        - match: state
        - connstate: new
        - require:
            - sls: basics.nftables.setup
        - require_in:
              - cmd: postgresql-sync


{% if pillar.get('duplicity-backup', {}).get('enabled', False) %}
# We're dumping the whole cluster, so we just pretend that /secure will always exist if
# duplicity backup is enabled. This is so because otherwise we might dump sensitive data on
# and unencrypted partition. This could be handled better if secure databases were handled
# by a separate postgresql cluster.
postgresql-backup-target:
    file.directory:
        - name: /secure/postgres-backup
        - user: postgres
        - group: root
        - mode: '0750'
        - makedirs: True
        - require:
            - secure-mount


postgresql-backup-prescript-folder:
    file.directory:
        - name: /etc/duplicity.d/daily/prescripts/postgres-backup
        - user: root
        - group: root
        - mode: '0755'
        - makedirs: True


postgresql-backup-postscript-folder:
    file.directory:
        - name: /etc/duplicity.d/daily/postscripts/postgres-backup
        - user: root
        - group: root
        - mode: '0755'
        - makedirs: True


postgresql-backup-prescript:
    file.managed:
        - name: /etc/duplicity.d/daily/prescripts/postgres-backup/clusterbackup.sh
        - contents: |
            #!/bin/bash
            # The below command will fail if there are more table spaces than those configured in this Salt config.
            su -s /usr/bin/bash -c "/usr/bin/pg_basebackup -D /secure/postgres-backup/backup \
                --waldir /secure/postgres-backup/wal \
                -X stream -R -T /secure/postgres/main=/secure/postgres-backup/backup-secure" postgres
        - user: root
        - group: root
        - mode: '0750'
        - require:
            - file: postgresql-backup-prescript-folder


postgresql-backup-postscript:
    file.managed:
        - name: /etc/duplicity.d/daily/postscripts/postgres-backup/removebackup.sh
        - contents: |
            #!/bin/bash
            # remove backup files after duplicity has processed them, because pg_basebackup will not
            # proceed if its target directory isn't empty.
            rm -rf /secure/postgres-backup/*
        - user: root
        - group: root
        - mode: '0750'
        - require:
            - file: postgresql-backup-postscript-folder


postgresql-backup-symlink:
    file.symlink:
        - name: /etc/duplicity.d/daily/folderlinks/postgres-backup
        - target: /secure/postgres-backup
        - require:
            - file: postgresql-backup-target
{% endif %}

# vim: syntax=yaml
