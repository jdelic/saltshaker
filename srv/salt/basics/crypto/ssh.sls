openssh:
    pkg.installed:
        - pkgs:
            - ssh
            # 10.6 is the first version with post-quantum host and user keys (mldsa44-ed25519). It comes from
            # trixie-backports through the pin in /etc/apt/preferences.d/trixie-backports.
            - openssh-server: '>=1:10.6'
            - openssh-client: '>=1:10.6'
            - libssh2-1t64
        - install_recommends: False
        - require:
            - file: backports-org-trixie
    service.running:
        - name: sshd
        - sig: sshd
        - enable: True


openssh-reload:
    service.running:
        - name: sshd
        - sig: sshd
        - enable: True
        - reload: True


openssh-config-folder:
    file.directory:
        - name: /etc/ssh/sshd_config.d
        - makedirs: True
        - user: root
        - group: root
        - mode: '0755'
        - require:
            - pkg: openssh


# the Debian package only creates host keys which are already listed in the sshd config, so on upgraded hosts
# this key would be missing
openssh-mldsa44-ed25519-host-key:
    cmd.run:
        - name: ssh-keygen -q -t mldsa44-ed25519 -N '' -f /etc/ssh/ssh_host_mldsa44_ed25519_key
        - creates: /etc/ssh/ssh_host_mldsa44_ed25519_key
        - require:
            - pkg: openssh


openssh-config:
    file.managed:
        - name: /etc/ssh/sshd_config.d/00-sshd_config.conf
        - source: salt://basics/crypto/sshd_config.jinja.conf
        - template: jinja
        - context:
            localaddresses: {{grains['ip4_interfaces'].get(pillar['ifassign']['internal'], [])}}
        - require:
            - file: openssh-config-folder
            - cmd: openssh-mldsa44-ed25519-host-key
        - watch_in:
            - service: openssh-reload


openssh-client-config:
    file.managed:
        - name: /etc/ssh/ssh_config.d/mn_tmux.conf
        - source: salt://basics/crypto/ssh_config.jinja.conf
        - template: jinja
        - user: root
        - group: root
        - mode: '0644'
        - require:
            - pkg: openssh


{% if pillar.get("crypto", {}).get("generate-secure-dhparams", True) %}
openssh-generate-moduli:
    cmd.run:
        - name: ssh-keygen -G /etc/ssh/moduli.tmp -b 2048
        - onlyif: grep -q " 1023 " /etc/ssh/moduli
        - unless: test -e /etc/ssh/moduli.tmp || test -e /etc/ssh/moduli.safe


openssh-filter-moduli:
    cmd.run:
        - name: ssh-keygen -T /etc/ssh/moduli.safe -f /etc/ssh/moduli.tmp && rm /etc/ssh/moduli.tmp
        - onlyif: test -e /etc/ssh/moduli.tmp
        - require:
            - cmd: openssh-generate-moduli


openssh-replace-moduli:
    file.rename:
        - name: /etc/ssh/moduli
        - source: /etc/ssh/moduli.safe
        - force: True
        - watch:
            - cmd: openssh-filter-moduli
        - watch_in:
            - service: openssh-reload
{% endif %}


# IPTABLES setup is performed with other core services in basics
