#!/usr/bin/env python3
"""
Tests for tools/saltshaker_secrets.py. They run the tool as a command on a copy of the files it reads and writes, so they
never touch the repository or your GnuPG keyring. They need openssl, gpg, python3-jinja2 and python3-yaml, but no network:
certbot is replaced with a script.

    python3 .tests/secrets-tool/test_saltshaker_secrets.py
"""
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jinja2
import yaml

REPO = Path(__file__).resolve().parents[2]
COPIED = ["tools/saltshaker_secrets.py", "vagrant/Vagrantfile", "vagrant/preseed-keys", "srv/pillar/config.sls",
          "srv/pillar/top.sls", "srv/pillar/shared/ssl.sls", "srv/salt/basics/crypto/maurusnet-rootca.crt",
          "etc/salt-minion/minion.d/saltshaker.conf"]
ANY_ERROR = object()
LEAF_FILES = {"smtp.sls": "smtp-local", "imap.sls": "imap-local", "vault-ssl.sls": "vault", "postgresql.sls": "postgresql",
              "dev-ssl.sls": "testmaincert"}

# Accepts the options certbot 4 has, shows the DNS record and waits like `certbot certonly --manual` does
FAKE_CERTBOT = """#!{python}
import argparse, pathlib, shutil, sys
p = argparse.ArgumentParser(allow_abbrev=False)
p.add_argument("command", choices=["certonly"])
for option in ("--config-dir", "--work-dir", "--logs-dir", "--preferred-challenges", "--email", "--key-type",
               "--elliptic-curve"):
    p.add_argument(option)
p.add_argument("-d", action="append")
for option in ("--manual", "--agree-tos", "--no-eff-email"):
    p.add_argument(option, action="store_true")
args = p.parse_args()
if (args.key_type, args.elliptic_curve) != ("ecdsa", "secp384r1"):
    sys.exit("wrong key type")
print("Please deploy a DNS TXT record under the name: _acme-challenge." + args.d[0])
print("Press Enter to Continue", flush=True)
if not sys.stdin.readline():
    sys.exit("no answer")
live = pathlib.Path(args.config_dir, "live", args.d[0])
live.mkdir(parents=True, exist_ok=True)
for name in ("cert.pem", "chain.pem"):
    shutil.copy("{cert}", live / name)
shutil.copy("{key}", live / "privkey.pem")
"""


def sh(*cmd, **kwargs):
    return subprocess.run([str(c) for c in cmd], check=True, text=True, capture_output=True, **kwargs).stdout


def file_mode(path):
    return stat.S_IMODE(path.stat().st_mode)


class ToolTest(unittest.TestCase):
    def setUp(self):
        # a short path, because GnuPG can't put its sockets in the test's home directory otherwise
        self.tmp = Path(tempfile.mkdtemp(prefix="sst-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "repo"
        for name in COPIED:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            if (REPO / name).is_dir():
                shutil.copytree(REPO / name, self.root / name)
            else:
                shutil.copy(REPO / name, self.root / name)
        self.secrets = self.root / "srv/pillar/shared/secrets"
        self.secrets.mkdir()
        self.work = self.root / ".saltshaker-secrets"
        self.home = self.tmp / "home"
        (self.home / ".gnupg").mkdir(parents=True, mode=0o700)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home), "LC_ALL": "C.UTF-8",
            "SALTSHAKER_SIGNING_KEY_PASSPHRASE": "signing", "SALTSHAKER_BACKUP_KEY_PASSPHRASE": "backup",
        }

    def tool(self, *args, expect=0, stdin="", **env):
        # without a terminal, so a program that prompts fails instead of waiting
        r = subprocess.run([sys.executable, self.root / "tools/saltshaker_secrets.py", *map(str, args)], input=stdin,
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**self.env, **env},
                           start_new_session=True, timeout=120, cwd=self.tmp)
        if expect is ANY_ERROR:
            self.assertNotEqual(0, r.returncode, r.stdout)
        else:
            self.assertEqual(expect, r.returncode, r.stdout)
        self.assertNotIn("Traceback", r.stdout)
        return r.stdout

    def init(self, *args, keys=False, **kwargs):
        if not keys:
            args = ("--no-signing-key", "--no-backup-key", *args)
        if not any(str(a).startswith("--prod-domains") for a in args):
            args = ("--prod-domains=", *args)
        if not any(str(a).startswith("--dev-domain") for a in args):
            args = ("--dev-domain=example.test", *args)
        return self.tool("init", "--no-input", *args, **kwargs)

    def pillar(self, name):
        loader = jinja2.FileSystemLoader(self.root / "srv/pillar")
        return yaml.safe_load(jinja2.Environment(loader=loader).get_template(name).render()) or {}

    def snapshot(self):
        """Everything in the repository except the work dir."""
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*")
                if p.is_file() and self.work not in p.parents}

    def leaf(self, name):
        path = self.tmp / f"{name}.crt"
        path.write_text(self.pillar(f"shared/secrets/{name}")["ssl"][LEAF_FILES[name]]["cert"].strip() + "\n")
        return path

    def make_ca(self, name, passphrase):
        cert, key = self.tmp / f"{name}.crt", self.tmp / f"{name}.key"
        sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-passout", f"pass:{passphrase}", "-keyout", key, "-out",
           cert, "-days", "4000", "-subj", f"/CN={name}", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        self.assertIn("ENCRYPTED", key.read_text())
        return cert, key

    def gpg(self, *args):
        return sh("gpg", "--batch", "--passphrase", "", "--pinentry-mode", "loopback", *args, env=self.env)

    def gpg_key(self, uid, *spec, old=False):
        self.gpg(*(["--faked-system-time", "20200101T000000!"] if old else []), "--quick-gen-key", uid, *spec)
        return re.search(r"^fpr:+([0-9A-F]+):", self.gpg("--with-colons", "--list-keys", f"={uid}"), re.M).group(1)

    def add_certbot(self):
        cert, key = self.tmp / "live.crt", self.tmp / "live.key"
        sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-subj", "/CN=live")
        script = self.bin / "certbot"
        script.write_text(FAKE_CERTBOT.format(python=sys.executable, cert=cert, key=key))
        script.chmod(0o755)
        return cert.read_text().strip()


class InitTest(ToolTest):
    def test_generates_a_complete_setup(self):
        output = self.init("--prod-domains=example.com", keys=True)
        for passphrase in ("signing", "backup"):
            self.assertNotRegex(output, rf"(?m)^\[cmd\].*passphrase[ =]{passphrase}")
        root_ca = self.root / "srv/salt/basics/crypto/examplecom-rootca-generated.crt"
        for name in LEAF_FILES:
            with self.subTest(name):
                sh("openssl", "verify", "-CAfile", root_ca, "-untrusted", self.work / "intermediate-ca.crt", self.leaf(name))
        self.assertEqual("example.test", self.pillar("config.sls")["config"]["domains"]["external"])
        self.assertIn("$testing_domain = 'example.test'", (self.root / "vagrant/Vagrantfile").read_text())
        for host in ("saltmaster", "test", "apps"):
            self.assertEqual(0o600, file_mode(self.root / f"vagrant/preseed-keys/{host}.example.test.pem"))
        self.assertIn("PRIVATE KEY", self.pillar("shared/secrets/gpg-package-signing.sls")["gpg"]["keys"]["package-signing"])

        gpg = self.pillar("shared/secrets/gpg-installed-keys.sls")["gpg"]
        self.assertIn("BEGIN PGP PUBLIC KEY", gpg["keys"]["saltshaker-backup-admin"])
        self.gpg("--trust-model", "always", "-r", gpg["installed-keys"]["saltshaker-backup-admin"]["fingerprint"],
                 "--encrypt", "--output", self.tmp / "encrypted", self.root / "vagrant/Vagrantfile")
        self.assertEqual(0o600, file_mode(self.home / ".gnupg/saltshaker_admin_secretkey.pem"))

        self.assertEqual({"root-ca.crt", "root-ca.key", "intermediate-ca.crt", "intermediate-ca.key",
                          ".saltshaker-secrets-workdir"}, {p.name for p in self.work.iterdir()})
        self.assertEqual(0o600, file_mode(self.work / "intermediate-ca.key"))

    def key_type(self, cert):
        return re.search(r"Public Key Algorithm: (.*)\n\s*Public-Key: \((\d+) bit", sh("openssl", "x509", "-noout", "-text",
                                                                                     input=cert)).groups()

    def test_key_types(self):
        self.init()
        for cert in (self.leaf("smtp.sls"), self.work / "intermediate-ca.crt", self.work / "root-ca.crt"):
            self.assertEqual(("id-ecPublicKey", "384"), self.key_type(cert.read_text()))
        self.init("--force", "--key-type=prime256v1")
        self.assertIn("deprecated", self.tool("renew-certs", "--no-input"))
        self.assertEqual(("id-ecPublicKey", "256"), self.key_type(self.leaf("smtp.sls").read_text()))
        self.assertNotIn("deprecated", self.tool("renew-certs", "--no-input", "--key-type=rsa:3072"))
        self.assertEqual(("rsaEncryption", "3072"), self.key_type(self.leaf("smtp.sls").read_text()))

    def test_failure_writes_nothing(self):
        before = self.snapshot()
        cases = {
            "signing key": ["--signing-key-expire=3years", "--no-backup-key"],
            "backup key": ["--backup-key-expire=3years", "--no-signing-key"],
            "certificate": ["--country=Germany", "--no-signing-key", "--no-backup-key"],
        }
        for name, args in cases.items():
            with self.subTest(name):
                output = self.init(*args, keys=True, expect=ANY_ERROR)
                self.assertIn("[error]", output)
                self.assertEqual(before, self.snapshot())
                self.assertEqual([".saltshaker-secrets-workdir"], [p.name for p in self.work.iterdir()])
        self.init()  # works without --force afterwards

    def test_failing_certbot_writes_nothing(self):
        self.add_certbot()
        before = self.snapshot()
        answers = ["init", "--dev-domain=example.test", "--prod-domains=example.com", "--internal-domain=example.internal",
                   "--org=O", "--country=DE", "--state=BY", "--locality=M", "--email=a@example.com", "--fetch-acme",
                   "--no-signing-key", "--no-backup-key"]
        self.tool(*answers, expect=ANY_ERROR)  # certbot gets no answer
        self.assertEqual(before, self.snapshot())
        output = self.tool(*answers, stdin="\n")
        self.assertIn("_acme-challenge.example.com", output)
        self.assertNotIn("TODO", str(self.pillar("shared/secrets/live-ssl.sls")))

    def test_failed_rerun_keeps_the_ca(self):
        self.init()
        before = self.snapshot(), (self.work / "intermediate-ca.key").read_text()
        self.init("--force", "--signing-key-expire=3years", "--no-backup-key", keys=True, expect=ANY_ERROR)
        self.assertEqual(before, (self.snapshot(), (self.work / "intermediate-ca.key").read_text()))

    def test_only_overwrites_with_force(self):
        self.init()
        before = self.snapshot()
        self.assertIn("--force", self.init(expect=2))
        self.assertEqual(before, self.snapshot())
        self.init("--force")
        self.assertNotEqual(before, self.snapshot())

    def test_default_domain_works_on_a_fresh_clone(self):
        key = self.root / "vagrant/preseed-keys/test.maurusnet.test.pem"
        before = key.read_text()
        self.init("--dev-domain=maurusnet.test")
        self.assertEqual(before, key.read_text())
        self.init("--dev-domain=maurusnet.test", "--force")
        self.assertNotEqual(before, key.read_text())

    def test_only_accepts_test_domains(self):
        before = self.snapshot()
        for domain in ("dev.example.org", "test", "example.test'"):
            with self.subTest(domain):
                self.assertIn(".test", self.init(f"--dev-domain={domain}", expect=2))
        self.assertEqual(before, self.snapshot())

    def test_machines_find_the_master_in_any_test_domain(self):
        self.assertIn("\nmaster: saltmaster\n", (self.root / "etc/salt-minion/minion.d/saltshaker.conf").read_text())
        self.assertIn("saltmaster*.test", yaml.safe_load((self.root / "srv/pillar/top.sls").read_text())["base"])

    def test_existing_root_ca_key_is_not_kept(self):
        cert, key = self.make_ca("root", "secret")
        args = (f"--root-ca-cert={cert}", f"--root-ca-key={key}")
        self.assertIn("passphrase", self.init(*args, expect=2, SALTSHAKER_ROOT_CA_KEY_PASSPHRASE="wrong"))
        self.init(*args, SALTSHAKER_ROOT_CA_KEY_PASSPHRASE="secret")
        sh("openssl", "verify", "-CAfile", cert, "-untrusted", self.work / "intermediate-ca.crt", self.leaf("smtp.sls"))
        self.assertEqual({"intermediate-ca.crt", "intermediate-ca.key", ".saltshaker-secrets-workdir"},
                         {p.name for p in self.work.iterdir()})
        self.tool("renew-certs", "--no-input")

    def test_existing_intermediate_ca_key_is_not_kept(self):
        root, root_key = self.make_ca("root", "secret")
        csr, cert, key, ext = (self.tmp / f"int.{e}" for e in ("csr", "crt", "key", "ext"))
        ext.write_text("basicConstraints=critical,CA:true\nkeyUsage=critical,keyCertSign,cRLSign\n")
        sh("openssl", "req", "-new", "-newkey", "rsa:2048", "-passout", "pass:int", "-keyout", key, "-out", csr,
           "-subj", "/CN=int")
        sh("openssl", "x509", "-req", "-in", csr, "-CA", root, "-CAkey", root_key, "-passin", "pass:secret",
           "-CAcreateserial", "-days", "3000", "-extfile", ext, "-out", cert)
        passphrase = {"SALTSHAKER_INTERMEDIATE_CA_KEY_PASSPHRASE": "int"}
        self.init(f"--root-ca-cert={root}", f"--intermediate-ca-cert={cert}", f"--intermediate-ca-key={key}", **passphrase)
        sh("openssl", "verify", "-CAfile", root, "-untrusted", cert, self.leaf("smtp.sls"))
        self.assertEqual([".saltshaker-secrets-workdir"], [p.name for p in self.work.iterdir()])
        self.assertIn("--intermediate-ca-key", self.tool("renew-certs", "--no-input", expect=2))
        self.tool("renew-certs", "--no-input", f"--intermediate-ca-key={key}", **passphrase)

    def test_long_paths(self):
        self.init(f"--work-dir={self.tmp / ('long' * 30)}", "--no-backup-key", "--signing-key", keys=True)

    def test_printed_command_repeats_the_run(self):
        output = self.init()
        command = output.split("Repeat with the same answers:\n")[1].split("\n")[0].strip()
        self.assertIn("--no-input", command)
        subprocess.run(command + " --force", shell=True, check=True, capture_output=True, env=self.env, cwd=self.root,
                       stdin=subprocess.DEVNULL)


class RenewCertsTest(ToolTest):
    def setUp(self):
        super().setUp()
        self.init()

    def test_keeps_names_and_replaces_keys(self):
        old = {name: self.leaf(name).read_text() for name in LEAF_FILES}
        names = {name: sh("openssl", "x509", "-noout", "-subject", "-ext", "subjectAltName", input=c) for name, c in old.items()}
        self.tool("renew-certs", "--no-input", "--leaf-days=100")
        for name in LEAF_FILES:
            with self.subTest(name):
                new = self.leaf(name).read_text()
                self.assertNotEqual(sh("openssl", "x509", "-noout", "-pubkey", input=old[name]),
                                    sh("openssl", "x509", "-noout", "-pubkey", input=new))
                self.assertEqual(names[name], sh("openssl", "x509", "-noout", "-subject", "-ext", "subjectAltName", input=new))
                ssl = self.pillar(f"shared/secrets/{name}")["ssl"][LEAF_FILES[name]]
                self.assertEqual(sh("openssl", "x509", "-noout", "-pubkey", input=new),
                                 sh("openssl", "pkey", "-pubout", input=ssl["key"].strip() + "\n"))

    def issue(self, san):
        csr, cert, key, ext = (self.tmp / f"db.{e}" for e in ("csr", "crt", "key", "ext"))
        ext.write_text(f"subjectAltName={san}\n")
        sh("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr, "-subj", "/CN=db.local")
        sh("openssl", "x509", "-req", "-in", csr, "-CA", self.work / "intermediate-ca.crt", "-CAkey",
           self.work / "intermediate-ca.key", "-CAcreateserial", "-days", "30", "-extfile", ext, "-out", cert)
        return cert.read_text(), key.read_text()

    def write_pillar(self, **values):
        (self.secrets / "db.sls").write_text("db:\n" + "".join(
            f"    {k}: |\n" + "".join(f"        {line}\n" for line in v.strip().split("\n")) for k, v in values.items()))

    def test_ip_addresses_and_other_names(self):
        cert, key = self.issue("DNS:db.local,IP:10.0.0.5,IP:fd00:123::5,email:db@example.com,URI:https://db.local/")
        self.write_pillar(cert=cert, key=key)
        self.tool("renew-certs", "--no-input")
        new = self.pillar("shared/secrets/db.sls")["db"]["cert"]
        self.assertNotEqual(cert.strip(), new.strip())
        names = ["openssl", "x509", "-noout", "-ext", "subjectAltName"]
        self.assertEqual(sh(*names, input=cert), sh(*names, input=new))
        self.assertIn("IP Address:10.0.0.5", sh(*names, input=new))

    def test_ignores_keys_it_cannot_read(self):
        cert, key = self.issue("DNS:db.local")
        other = sh("openssl", "genpkey", "-quiet", "-algorithm", "RSA", "-aes256", "-pass", "pass:x")
        self.write_pillar(cert=cert, other=other, key=key)
        self.tool("renew-certs", "--no-input")
        db = self.pillar("shared/secrets/db.sls")["db"]
        self.assertEqual(other.strip(), db["other"].strip())
        self.assertNotEqual(cert.strip(), db["cert"].strip())

    def test_skips_a_certificate_without_a_readable_key(self):
        cert, _key = self.issue("DNS:db.local")
        self.write_pillar(cert=cert)
        self.assertIn("no unencrypted private key", self.tool("renew-certs", "--no-input"))
        self.assertEqual(cert.strip(), self.pillar("shared/secrets/db.sls")["db"]["cert"].strip())


class AddGpgKeyTest(ToolTest):
    def installed(self):
        return self.pillar("shared/secrets/gpg-installed-keys.sls")["gpg"]

    def test_adds_and_replaces_keys(self):
        one, two = (self.gpg_key(f"{n} <{n}@example.com>", "default", "default", "never") for n in ("one", "two"))
        armored = self.tmp / "one.asc"
        armored.write_text(self.gpg("--armor", "--export", one))
        self.tool("add-gpg-key", f"--file={armored}", "--name=a")
        self.tool("add-gpg-key", f"--key-id={one}", "--name=b")
        self.tool("add-gpg-key", f"--url={armored.as_uri()}", "--name=c")
        self.tool("add-gpg-key", "--key-id=two@example.com", "--name=b")
        gpg = self.installed()
        self.assertEqual({"a": one, "b": two, "c": one}, {k: v["fingerprint"] for k, v in gpg["installed-keys"].items()})
        self.assertEqual(armored.read_text().strip(), gpg["keys"]["a"].strip())

    def test_ignores_keys_that_cannot_encrypt(self):
        self.gpg_key("Old <me@example.com>", "default", "default", "1y", old=True)
        self.gpg_key("Signing <me@example.com>", "ed25519", "sign", "never")
        self.assertIn("expired", self.tool("add-gpg-key", "--key-id=me@example.com", expect=2))
        self.assertFalse((self.secrets / "gpg-installed-keys.sls").exists())
        good = self.gpg_key("Good <me@example.com>", "default", "default", "never")
        self.tool("add-gpg-key", "--key-id=me@example.com")
        self.assertEqual(good, self.installed()["installed-keys"]["saltshaker-backup-admin"]["fingerprint"])

    def test_refuses_an_ambiguous_key_id(self):
        keys = [self.gpg_key(f"{n} <me@example.com>", "default", "default", "never") for n in ("One", "Two")]
        output = self.tool("add-gpg-key", "--key-id=me@example.com", expect=2)
        for key in keys:
            self.assertIn(key, output)
        self.tool("add-gpg-key", f"--key-id={keys[1]}")

    def test_reports_errors_without_a_traceback(self):
        self.assertIn("[error]", self.tool("add-gpg-key", "--url=http://127.0.0.1:1/key", expect=2))
        self.assertIn("[error]", self.tool("add-gpg-key", f"--file={self.tmp}", expect=2))

    def test_keyserver_search_needs_input(self):
        output = self.tool("add-gpg-key", "--no-input", "--source=keyserver", "--key-id=me@example.com", expect=2)
        self.assertIn("fingerprint", output)
        self.assertNotIn("[cmd]", output)


class UpdateAcmeTest(ToolTest):
    args = ("update-acme", "--prod-domains=example.com", "--acme-email=a@example.com")

    def test_shows_the_dns_record(self):
        cert = self.add_certbot()
        self.assertIn("_acme-challenge.example.com", self.tool(*self.args, stdin="\n"))
        self.assertEqual(cert, self.pillar("shared/secrets/live-ssl.sls")["ssl"]["maincert"]["cert"].strip())

    def test_needs_input(self):
        self.add_certbot()
        self.assertIn("--no-input", self.tool(*self.args, "--no-input", expect=2))


class CleanTest(ToolTest):
    def test_keeps_the_ca(self):
        self.init()
        (self.work / "leftover").write_text("x")
        self.tool("clean")
        self.assertFalse((self.work / "leftover").exists())
        self.tool("renew-certs", "--no-input")
        self.tool("clean", "--all")
        self.assertFalse(self.work.exists())

    def test_only_cleans_its_own_directories(self):
        other = self.tmp / "other"
        other.mkdir()
        (other / "file").write_text("x")
        self.init(f"--work-dir={other}")
        for args in ([], ["--all"]):
            self.assertIn("wasn't created by this tool", self.tool("clean", f"--work-dir={other}", *args, expect=2))
        self.assertTrue((other / "file").exists())
        own = self.tmp / "own"
        self.init(f"--work-dir={own}", "--force")
        self.tool("clean", f"--work-dir={own}", "--all")
        self.assertFalse(own.exists())


if __name__ == "__main__":
    unittest.main()
