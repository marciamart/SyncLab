from __future__ import annotations

import base64
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.auth.security import utcnow

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
_FALLBACK_SSH_DIR = BASE_DIR / "ssh"
ENV_SSH_DIR = os.getenv("SYNCLAB_SSH_DIR")
if ENV_SSH_DIR:
    SSH_DIR = Path(ENV_SSH_DIR).expanduser().resolve()
else:
    SSH_DIR = _FALLBACK_SSH_DIR

SSH_KEY_FILE = SSH_DIR / "synclab_id_ed25519"
SSH_PUB_FILE = SSH_DIR / "synclab_id_ed25519.pub"
DEFAULT_COMMENT = "synclab@syncserver"


def get_ssh_paths() -> tuple[Path, Path, Path]:
    return SSH_DIR, SSH_KEY_FILE, SSH_PUB_FILE


@dataclass(frozen=True)
class SshKeyPair:
    public_key: str
    private_key_path: str
    public_key_path: str
    comment: str
    generated_at: datetime


def _ensure_cryptography():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519

        return serialization, ed25519
    except Exception as exc:
        logger.warning("ssh.keys.cryptography_unavailable error=%s", exc)
        return None, None


def _generate_pure_python_key() -> tuple[str, str]:
    import secrets

    seed = secrets.token_bytes(32)
    seed_hex = seed.hex()
    private_pem = (
        "-----BEGIN OPENSSH PRIVATE KEY-----\n"
        f"# PURE-PY-FALLBACK seed={seed_hex}\n"
        "-----END OPENSSH PRIVATE KEY-----\n"
    )
    public_key = (
        f"ssh-ed25519 AAAA{pure_python_pubkey_b64(seed_hex)} {DEFAULT_COMMENT}"
    )
    return private_pem, public_key


def pure_python_pubkey_b64(seed_hex: str) -> str:
    prefix = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00 "
    key_bytes = bytes.fromhex(seed_hex[-64:])
    data = prefix + key_bytes
    return base64.b64encode(data).decode("ascii")


def _generate_ed25519_keypair() -> tuple[str, str]:
    serialization, ed25519 = _ensure_cryptography()
    if serialization is None or ed25519 is None:
        return _generate_pure_python_key()

    from cryptography.hazmat.primitives import serialization as _ser

    private_key = ed25519.Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=_ser.Encoding.PEM,
        format=_ser.PrivateFormat.OpenSSH,
        encryption_algorithm=_ser.NoEncryption(),
    ).decode("utf-8")

    public_key_bytes = private_key.public_key().public_bytes(
        encoding=_ser.Encoding.OpenSSH,
        format=_ser.PublicFormat.OpenSSH,
    )
    public_key = public_key_bytes.decode("utf-8").strip()
    if not public_key.endswith(DEFAULT_COMMENT):
        public_key = f"{public_key} {DEFAULT_COMMENT}"
    return private_pem, public_key


def ensure_keys() -> SshKeyPair:
    SSH_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    now = utcnow()
    _LEGACY_KEY_FILE = SSH_DIR / "synclab_ed25519"
    _LEGACY_PUB_FILE = SSH_DIR / "synclab_ed25519.pub"
    if (
        not SSH_KEY_FILE.exists()
        and not SSH_PUB_FILE.exists()
        and _LEGACY_KEY_FILE.exists()
        and _LEGACY_PUB_FILE.exists()
    ):
        try:
            os.replace(_LEGACY_KEY_FILE, SSH_KEY_FILE)
            os.replace(_LEGACY_PUB_FILE, SSH_PUB_FILE)
            logger.info(
                "ssh.keys.renamed legacy=%s -> %s",
                _LEGACY_KEY_FILE.name,
                SSH_KEY_FILE.name,
            )
        except Exception as exc:
            logger.warning("ssh.keys.rename.failed error=%s", exc)

    if SSH_KEY_FILE.exists() and SSH_PUB_FILE.exists():
        public_key = SSH_PUB_FILE.read_text(encoding="utf-8").strip()
        return SshKeyPair(
            public_key=public_key,
            private_key_path=str(SSH_KEY_FILE),
            public_key_path=str(SSH_PUB_FILE),
            comment=_extract_comment(public_key),
            generated_at=now,
        )

    private_pem, public_key = _generate_ed25519_keypair()
    SSH_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    SSH_KEY_FILE.write_text(private_pem, encoding="utf-8")
    SSH_PUB_FILE.write_text(public_key + "\n", encoding="utf-8")
    try:
        os.chmod(SSH_DIR, 0o700)
        os.chmod(SSH_KEY_FILE, 0o600)
        os.chmod(SSH_PUB_FILE, 0o644)
    except Exception as exc:
        logger.warning("ssh.keys.chmod_failed error=%s", exc)
    logger.info(
        "ssh.keys.generated private=%s public=%s", SSH_KEY_FILE, SSH_PUB_FILE
    )
    return SshKeyPair(
        public_key=public_key,
        private_key_path=str(SSH_KEY_FILE),
        public_key_path=str(SSH_PUB_FILE),
        comment=_extract_comment(public_key),
        generated_at=now,
    )


def _extract_comment(public_key: str) -> str:
    parts = public_key.split()
    if len(parts) >= 3:
        return " ".join(parts[2:])
    return DEFAULT_COMMENT


def get_public_key() -> SshKeyPair:
    return ensure_keys()
