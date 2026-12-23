"""Secure Boot and TPM2 PCR 11 key generation helpers."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.solstice_build.config import ImageConfig


def secure_boot_keygen(kind: str, config: ImageConfig) -> int:
    key = config.root / "files/boot-keys/private/secure-boot.key"
    cert = config.root / "files/boot-keys/modules/linux-module-cert.crt"
    if kind == "release":
        cn = f"{config.name.capitalize()} Secure Boot Signing Key"
    elif kind == "test":
        cn = f"TEST {config.name.capitalize()} Secure Boot Signing Key - do not ship"
    elif kind == "ephemeral":
        cn = f"TEST {config.name.capitalize()} Secure Boot Signing Key - do not ship"
        cert = config.root / "files/boot-keys/private/secure-boot.crt"
    else:
        print("kind must be release, test, or ephemeral", file=sys.stderr)
        return 1

    if key.exists() or cert.exists():
        print(f"Refusing to overwrite {key} or {cert}", file=sys.stderr)
        return 1

    key.parent.mkdir(parents=True, exist_ok=True)
    cert.parent.mkdir(parents=True, exist_ok=True)
    conf_text = (
        "[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n"
        f"[dn]\nO={config.sbom_organization}\nOU={config.name.capitalize()}\nCN={cn}\n"
        "[ext]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature\n"
        "extendedKeyUsage=codeSigning\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n"
    )
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as fh:
        fh.write(conf_text)
        conf_path = Path(fh.name)
    try:
        old_umask = os.umask(0o077)
        try:
            subprocess.run(
                [
                    "openssl", "req", "-x509", "-new", "-quiet",
                    "-config", str(conf_path),
                    "-newkey", "rsa:4096", "-sha256", "-nodes", "-days", "36500",
                    "-keyout", str(key), "-out", str(cert),
                ],
                check=True,
            )
        finally:
            os.umask(old_umask)
        cert.chmod(0o644)
        subprocess.run(["openssl", "x509", "-in", str(cert), "-noout", "-subject", "-enddate", "-fingerprint", "-sha256"], check=True)
    finally:
        conf_path.unlink(missing_ok=True)
    return 0


def pcr_keygen(kind: str, config: ImageConfig) -> int:
    priv = config.root / "files/boot-keys/private/tpm2-pcr-private-key.pem"
    if kind == "release":
        pub = config.root / "files/boot-keys/pcr/tpm2-pcr-public-key.pem"
    elif kind == "ephemeral":
        pub = config.root / "files/boot-keys/private/tpm2-pcr-public-key.pem"
    else:
        print("kind must be release or ephemeral", file=sys.stderr)
        return 1

    if priv.exists() or pub.exists():
        print(f"Refusing to overwrite {priv} or {pub}", file=sys.stderr)
        return 1

    priv.parent.mkdir(parents=True, exist_ok=True)
    pub.parent.mkdir(parents=True, exist_ok=True)
    old_umask = os.umask(0o077)
    try:
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(priv)],
            check=True,
        )
    finally:
        os.umask(old_umask)
    subprocess.run(["openssl", "pkey", "-in", str(priv), "-pubout", "-out", str(pub)], check=True)
    pub.chmod(0o644)
    return 0
