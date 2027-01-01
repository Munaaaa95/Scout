"""Encrypts what Scout keeps for people, such as their Gmail sign-in, and the backups that leave this computer. The key is a file kept apart from the data."""

import os
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

_lock = threading.Lock()


class CantDecrypt(RuntimeError):
    pass


def key_path() -> Path:
    return Path(os.getenv("SCOUT_KEY_FILE") or "secrets/scout.key")


def _make_key(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Never replaces a key that's there. Only this computer's user may read it (Windows uses the folder's permissions).
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(Fernet.generate_key())


def encrypt(text: str) -> bytes:
    return encrypt_bytes(text.encode())


def encrypt_bytes(data: bytes) -> bytes:
    path = key_path()
    with _lock:
        if not path.exists():
            _make_key(path)
        return Fernet(path.read_bytes().strip()).encrypt(data)


def decrypt(data: bytes) -> str:
    return decrypt_bytes(data).decode()


def decrypt_bytes(data: bytes) -> bytes:
    try:
        return Fernet(key_path().read_bytes().strip()).decrypt(data)
    except (FileNotFoundError, InvalidToken, ValueError) as exc:  # ValueError: the key file is damaged
        raise CantDecrypt("the key is missing or isn't the one this was encrypted with") from exc
