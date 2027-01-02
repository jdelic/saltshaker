# This is a collection of URLs that different states use to download packages /
# archives / other things. They are here so that they can be easily overridden,
# for example in local.url_overrides for a local development file server/debian
# mirror if you have such a thing

repos:
    aptly: deb [signed-by=/etc/apt/keyrings/aptly-archive.gpg arch=amd64] http://repo.aptly.info/ squeeze main
    aptly-nightly: deb [signed-by=/etc/apt/keyrings/aptly-nightly-archive.gpg arch=amd64] http://repo.aptly.info/ nightly main
    docker: deb [signed-by=/etc/apt/keyrings/docker-archive.gpg arch=amd64] https://download.docker.com/linux/debian trixie stable
    haproxy: deb [signed-by=/etc/apt/keyrings/haproxy-archive-keyring.gpg arch=amd64] http://haproxy.debian.net trixie-backports-3.2 main
    maurusnet: deb [signed-by=/etc/apt/keyrings/maurusnet-package-archive.gpg arch=amd64] http://repo.maurus.net/release/trixie mn-release main
    postgresql: deb [signed-by=/etc/apt/keyrings/postgresql-archive.gpg arch=amd64] http://apt.postgresql.org/pub/repos/apt/ trixie-pgdg main
    saltstack: deb [signed-by=/etc/apt/keyrings/salt-archive-keyring.gpg arch=amd64] https://packages.broadcom.com/artifactory/saltproject-deb/ stable main
    trixie: deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg arch=amd64] http://ftp-stud.hs-esslingen.de/debian/ trixie main contrib
    trixie-backports: deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg arch=amd64] http://ftp-stud.hs-esslingen.de/debian/ trixie-backports main
    trixie-security: deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg arch=amd64] http://security.debian.org/debian-security trixie-security main
    trixie-updates: deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg arch=amd64] http://deb.debian.org/debian trixie-updates main


#   pgpkey: Set this to a salt:// url if you need to deploy your own repo signing key
#           If you need to deploy more than one key, you should really write your own
#           state for that!

urls:
    acme: https://github.com/acmesh-official/acme.sh/archive/refs/tags/3.1.8.zip
    concourse: https://github.com/concourse/concourse/releases/download/v8.3.4/concourse-8.3.4-linux-amd64.tgz
    concourse-fly: https://github.com/concourse/concourse/releases/download/v8.3.4/fly-8.3.4-linux-amd64.tgz
    consul: https://releases.hashicorp.com/consul/2.1.1/consul_2.1.1_linux_amd64.zip
    consul-template: https://releases.hashicorp.com/consul-template/0.43.1/consul-template_0.43.1_linux_amd64.zip
    envoy: https://github.com/envoyproxy/envoy/releases/download/v1.40.2/envoy-1.40.2-linux-x86_64
    nomad: https://releases.hashicorp.com/nomad/2.1.1/nomad_2.1.1_linux_amd64.zip
    nomad-autoscaler: https://releases.hashicorp.com/nomad-autoscaler/0.6.0/nomad-autoscaler_0.6.0_linux_amd64.zip
    nomad-cni: https://github.com/containernetworking/plugins/releases/download/v1.10.0/cni-plugins-linux-amd64-v1.10.0.tgz
    vault: https://releases.hashicorp.com/vault/2.2.3/vault_2.2.3_linux_amd64.zip
    vault-gpg-plugin: https://github.com/LeSuisse/vault-gpg-plugin/releases/download/v0.6.3/linux_amd64.zip
    vault-ssh-helper: https://releases.hashicorp.com/vault-ssh-helper/0.2.4/vault-ssh-helper_0.2.4_linux_amd64.zip


hashes:
    acme: sha256=81e0d26676c338b89312095976060933f6637fa6953c73d83532f6844fc8e95b
    concourse: sha256=1fdeda7affb67b0e572761d8045913f0c3124a73159ac53f97122292844b2b84
    concourse-fly: sha256=1ee9dcb1a312a2db3ebb998fbc6655ee72d806d9d6412f2ab137eb1b9b99fb6c
    consul: sha256=af7da1643d57c7283c6c87a38de587a29ee81d2e6d96596e5afd3234e5d5be60
    consul-template: sha256=4f3afadcc6612abf55ae7c9c3328955bfeb43becffe15d2972acf0e0a194c339
    envoy: sha256=1d64506e25c1844f146162ddb2ece7010fa4e784faddb40a079021491f1f03cc
    nomad: sha256=073084f7690fdaea756ff1eff8b669b25c3a6c17778f19ae0c47606973ed3f39
    nomad-autoscaler: sha256=1d404b456a36a477a8c8cf26de2f79c1ad13510d0b241036f056e0675addeb15
    nomad-cni: sha256=ce8603d6a1bd448efba5bd6dc44f38dce349f821aa57e1bb354b52628ebf1853
    vault: sha256=20510e55f84c231b78d216539fa0fc8e0116ce1e67ddd6b0f6d57eb730fc3216
    vault-gpg-plugin: sha256=975115ef6e870cd5429efe99cffc8ce1f8c17350d9fbab02527e4de9ff436e62
    vault-ssh-helper: sha256=1fd74ccfe4de134dcc527771c9eaaa2f95756975c11baff136eecdbe56bd0e1d
