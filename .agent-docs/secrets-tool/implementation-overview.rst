Implementation Overview
=======================

Goal
----
Build a Python CLI tool that initializes the SaltShaker secrets pillar set from scratch. The tool generates:

- Root CA and intermediate (sub) CA using OpenSSL (ECC keys).
- Internal service certificates for ``smtp.local``, ``imap.local``, ``vault.local``, ``postgresql.local``.
- Development wildcard certificate for ``*.{dev_domain}`` signed by the intermediate CA.
- Production wildcard certificate for ``*.{prod_domain}`` via ACME DNS challenge (Certbot or compatible client).
- GPG signing key (public + secret) for Debian repo signing.
- Managed backup/admin GPG public key material for the shared Salt keyring.
- Vagrant preseed minion/master keys for the local test machines plus a testing-domain update in ``vagrant/Vagrantfile``.
- Pillar files in ``srv/pillar/shared/secrets/`` plus CA certs in ``srv/salt/basics/crypto/``.

Scope
-----
- Default target for generated pillars: ``saltshaker/srv/pillar/shared/secrets``.
- Default target for CA certs: ``saltshaker/srv/salt/basics/crypto`` (root CA)
- No network calls unless ACME is explicitly requested by the user.
- Does not manage AWS Vault credentials (explicitly ignored).

CLI Shape
---------
- Entry point: ``saltshaker/tools/saltshaker_secrets.py`` (Python).
- The tool is a single file that only uses Python's standard library. Its tests are in ``.tests/secrets-tool`` and run it
  as a command: ``python3 .tests/secrets-tool/test_saltshaker_secrets.py``.
- Subcommands: ``init`` (interactive by default), ``update-acme``, ``add-gpg-key``, ``renew-certs``,
  ``replace-intermediate-ca``, ``replace-root-ca``, ``clean``.
- Options every subcommand takes (after the subcommand name): ``--verbose``, ``--color``/``--no-color``,
  ``--no-input`` (never prompt; use defaults where there are any and fail naming the missing option otherwise) and
  ``--work-dir``. ``--no-input`` can't be combined with ACME (certbot shows DNS records to create) or with searching
  the keyserver by email (gpg asks which key to use). ``init``, ``update-acme`` and ``add-gpg-key`` also take ``--secrets-dir``.
- ``--force`` exists only on ``init`` and means "overwrite existing output files". ``update-acme`` always replaces
  ``live-ssl.sls`` and ``add-gpg-key`` always replaces a key with the same ``--name``, because updating is what they
  are for.
- Existing public keys use the same option names everywhere: a source (``keyring``, ``keyserver``, ``url`` or
  ``file``), a key ID for the keyring and keyserver sources, a URL or a file. The source defaults to what the other
  options imply (a key ID alone means the local keyring). The key must be able to encrypt: expired, revoked and
  sign-only keys are refused, and so is a key ID that matches more than one usable key.

  - ``add-gpg-key [--source S] [--key-id ID | --url URL | --file PATH] [--gpg-home PATH] [--name NAME]``
  - ``init``: ``--backup-key-source`` (also ``generate``), ``--backup-key-id``, ``--backup-key-url``,
    ``--backup-key-file``, ``--backup-key-gpg-home``

- Generated keys: ``--signing-key``/``--no-signing-key`` with ``--signing-key-uid``, ``--signing-key-type``,
  ``--signing-key-length``, ``--signing-key-expire``; ``--backup-key``/``--no-backup-key`` with the same
  ``--backup-key-*`` options plus ``--backup-key-export-secret PATH``/``--no-backup-key-export-secret``.
- Passphrases are never command line options. They come from ``--signing-key-passphrase-file``/
  ``--backup-key-passphrase-file``, from ``SALTSHAKER_SIGNING_KEY_PASSPHRASE``/``SALTSHAKER_BACKUP_KEY_PASSPHRASE``,
  or from a hidden prompt, and they reach gpg on stdin. The command to repeat the run that ``init`` prints never
  contains them.
- ``init`` collects every answer and generates everything in a temporary directory in the work dir before it writes
  anything, so a missing value or a failing gpg or certbot doesn't leave a half-initialized secrets directory. Only
  the CA it generated is kept in the work dir. The decrypted copy of an existing CA's key never is.
- An existing CA, instead of generating a root and intermediate CA:

  - a root CA: ``--root-ca-cert`` and ``--root-ca-key`` (``--root-ca-key-passphrase-file`` or
    ``SALTSHAKER_ROOT_CA_KEY_PASSPHRASE`` for an encrypted key). ``init`` generates an intermediate CA under it.
  - an intermediate CA: ``--intermediate-ca-cert`` and ``--intermediate-ca-key``
    (``--intermediate-ca-key-passphrase-file`` or ``SALTSHAKER_INTERMEDIATE_CA_KEY_PASSPHRASE``), plus ``--root-ca-cert``
    of the root that signed it. ``init`` issues the certificates from it.

  ``init`` checks the keys, the chain and the CA flags first. A root CA already in the crypto dir (like ``maurusnet-rootca.crt``)
  is used in place, and ``config.sls`` lists it in ``install_generated_ca_certs`` only if ``shared/ssl.sls`` doesn't
  install it already.
- ``--key-type`` of ``init`` defaults to ``secp384r1``, because NIST deprecated P-256 in December 2026. ACME
  certificates always use it. OpenSMTPD 7.6
  doesn't start with ed25519 or ML-DSA keys.
- Validity: generated root and intermediate CAs 3650 days (``--root-days``, ``--intermediate-days``), service and dev
  wildcard certificates 825 days (``--leaf-days``).
- Without ``--force``, ``init`` refuses before generating anything if any of its output files exists. Complete Vagrant
  preseed key pairs, like the tracked ones for the default domain, are kept instead.
- ``renew-certs`` reissues every certificate in the secrets pillar that the intermediate CA (or the one currently
  in ``common.sls``) issued, valid or expired: a new key (of the same type unless ``--key-type`` is given), the old subject and subjectAltName, and
  ``--leaf-days`` validity. It only replaces PEM blocks, so hand-written pillar files keep their structure. The
  intermediate CA defaults to the certificate in ``common.sls`` and ``intermediate-ca.key`` in the work dir, and must
  chain to the root CA ``config.sls`` installs (or ``--root-ca-cert``). A new intermediate CA
  (``--intermediate-ca-cert``/``--intermediate-ca-key``) also replaces the old one in ``common.sls`` and inline chains.
- ``replace-intermediate-ca`` and ``replace-root-ca`` generate a new CA with the same subject and reissue everything the
  old one issued, in one run. They share ``reissue_certs()`` with ``renew-certs``, print what has to happen on the
  servers, and change nothing if a certificate in the pillar would be left without its CA.

  - ``replace-intermediate-ca`` needs the root CA's key (``--root-ca-key``, default ``root-ca.key`` in the work dir).
    ``replace-root-ca`` needs no old key, and also replaces the intermediate CA.
  - There is no phase in which servers trust both root CAs. Connections between servers fail from the first highstate
    until all servers have the new root CA and were rebooted. That's a deliberate simplification.
  - A root CA named ``*-generated.crt`` is replaced in place, so servers stop trusting the old one. Any other file, like
    ``maurusnet-rootca.crt``, stays, because it may have other uses (APT repositories). The new one is called
    ``<name>-generated.crt`` and ``config.sls`` is updated.
  - The old CA is moved to ``replaced-<run id>`` in the work dir until ``clean`` removes it.
  - ``--key-type`` applies to the CAs and the certificates and defaults to ``secp384r1``.
- ``clean`` keeps the CA certificates and keys in the work dir (``renew-certs`` needs them) unless ``--all`` is given. It
  only touches the default work dir and directories the tool created (they contain ``.saltshaker-secrets-workdir``).
- Placeholders and stubs (``live-ssl.sls`` without ACME, ``smtp-relay.sls``, ``gpg-package-signing.sls`` with
  ``--no-signing-key``) are only written when the file doesn't exist, even with ``--force``, so they never replace
  real settings. The backup key is merged into ``gpg-installed-keys.sls`` like ``add-gpg-key`` does.
- Other ``init`` options: ``--dev-domain`` (e.g. ``maurusnet.test``; has to end in ``.test``, because
  ``top.sls`` targets development machines with ``*.test``), ``--prod-domains`` (comma list; an empty value
  means none), ``--internal-domain`` (defaults to a sanitized form of the first prod domain such as
  ``maurusnet.internal``), ``--crypto-dir``, ``--config-pillar``, ``--vagrantfile``, ``--preseed-keys-dir``, CA
  subject fields, validity periods, ``--fetch-acme`` and ``--acme-email``. ACME uses the manual DNS challenge only.

Core Outputs
------------
- ``srv/pillar/shared/secrets/common.sls``: intermediate CA cert (for chains).
- ``dev-ssl.sls``: wildcard dev cert + key + chain.
- ``live-ssl.sls``: wildcard prod cert + key + chain (ACME). If ACME not run, create a placeholder with instructions.
- ``smtp.sls`` / ``imap.sls`` / ``vault-ssl.sls`` / ``postgresql.sls``: leaf certs signed by intermediate CA.
- ``smtp-relay.sls``: the external transactional relay, disabled, with a commented example to enable it.
- ``gpg-package-signing.sls``: public + private key blocks.
- ``gpg-installed-keys.sls``: public keys imported into the managed shared keyring. Optional; written by ``init`` and ``add-gpg-key``.
- ``vagrant/preseed-keys/*.pem`` / ``*.pub``: generated RSA keypairs for ``saltmaster.{dev_domain}``, ``test.{dev_domain}`` and ``apps.{dev_domain}``.
- ``vagrant/Vagrantfile``: rewritten so the managed testing-domain constant matches ``--dev-domain``.
- ``srv/salt/basics/crypto/[domain]-rootca-generated.crt``: root CA cert. The suffix keeps it apart from CA files tracked in the repository (``maurusnet-rootca.crt`` is installed on every node for APT repositories). Because the name is stable, ``init`` refuses to run again when it exists, unless ``--force`` is given, which replaces it. Every text file ``init`` writes starts with a comment naming the run (the Unix time in hex).

Secrets Handling
----------------
- Keys are generated on disk, embedded in pillar files as PEM blocks.
- Private key files are stored in a working directory under ``.saltshaker-secrets/`` (gitignored) for user backup.
- The tool can optionally export a ``.tar`` bundle of generated key material.

Assumptions (to confirm)
------------------------
- The intermediate CA should be the signing CA for all internal + dev wildcard certificates.
- Maurus.netowrks Root CA should be installed globally across nodes via ``basics/crypto/ssl.sls`` (``maurusnet-rootca.crt``).
- The new root CA should be installed globally across nodes via ``basics/crypto/ssl.sls`` (``[domain]-rootca-generated.crt``).
- The production wildcard is only retrieved via ACME DNS challenge.

Risks
-----
- Incorrect pillar file structure could break Salt file/contents_pillar references.
- ACME DNS manual challenge requires manual DNS changes and operator time.
- GPG key generation parameters (algo, expiration, UID) may need to match existing CI expectations.
- Backup/admin GPG key import may require network access if fetched from keys.openpgp.org or a URL.
