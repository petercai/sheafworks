"""Carry Chrome/Edge logins to another Windows account or PC.

Chromium encrypts cookies, saved passwords, card numbers and its sign-in token with one AES-256
key (``v10`` values: ``b"v10" + nonce(12) + ciphertext + tag(16)``). The key sits in
``Local State`` (``os_crypt.encrypted_key``), wrapped with Windows DPAPI for this user on this PC.

Export unwraps that key and stores it encrypted with a passphrase (scrypt + AES-GCM).
Import unwraps it with the passphrase and re-encrypts every ``v10`` value for the target
browser's own key, so profiles already there keep working. ``v20`` values (app-bound
encryption) are bound to the PC by the browser itself and cannot move; they are counted.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import logging
import os
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from sheafworks.chrome.sqlite_util import open_snapshot

log = logging.getLogger(__name__)

V10 = b"v10"
V20 = b"v20"
NONCE = 12
DPAPI_PREFIX = b"DPAPI"
SCRYPT = {"n": 2**15, "r": 8, "p": 1}
WRAP_AAD = b"sheafworks-os-crypt-key-v1"

# (database, table, column, is_cookie_table). Missing files, tables or columns are skipped.
ENCRYPTED_COLUMNS: tuple[tuple[str, str, str, bool], ...] = (
    ("Network/Cookies", "cookies", "encrypted_value", True),
    ("Cookies", "cookies", "encrypted_value", True),
    ("Extension Cookies", "cookies", "encrypted_value", True),
    ("Login Data", "logins", "password_value", False),
    ("Login Data", "password_notes", "value", False),
    ("Login Data For Account", "logins", "password_value", False),
    ("Login Data For Account", "password_notes", "value", False),
    ("Web Data", "credit_cards", "card_number_encrypted", False),
    ("Web Data", "local_ibans", "value_encrypted", False),
    ("Web Data", "token_service", "encrypted_token", False),
)


class OsCryptError(Exception):
    """User-facing failure around Chrome/Edge login encryption."""


class WrongPassphrase(OsCryptError):
    pass


def supported() -> bool:
    """Only Windows keeps the key where Sheafworks can re-wrap it (macOS Keychain / Linux keyrings differ)."""
    return sys.platform == "win32"


# ---------------------------------------------------------------------- DPAPI
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    if not supported():
        raise OsCryptError("Chrome/Edge login keys can only be handled on Windows.")
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = _Blob()
    crypt32 = ctypes.windll.crypt32
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    # Same signature for both: (in, description, entropy, reserved, prompt, flags, out).
    ok = call(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target))
    if not ok:
        raise OsCryptError(f"Windows could not {'protect' if protect else 'unlock'} the browser key (error {ctypes.GetLastError()}).")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(target.pbData)


# ---------------------------------------------------------------------- Local State key
def _read_local_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise OsCryptError(f"Could not read {path}: {error}") from error
    return data if isinstance(data, dict) else {}


def read_master_key(local_state: Path) -> bytes | None:
    """The browser's AES key, or None when the browser has not created one yet."""
    encoded = _read_local_state(local_state).get("os_crypt", {}).get("encrypted_key")
    if not encoded:
        return None
    wrapped = base64.b64decode(encoded)
    if not wrapped.startswith(DPAPI_PREFIX):
        raise OsCryptError(f"Unknown key format in {local_state}.")
    key = _dpapi(wrapped[len(DPAPI_PREFIX):], protect=False)
    log.info("os_crypt key read local_state=%s fingerprint=%s", local_state, fingerprint(key))
    return key


def ensure_master_key(local_state: Path) -> bytes:
    """The target browser's key; creates one (the browser adopts it) if it has never run."""
    existing = read_master_key(local_state)
    if existing is not None:
        return existing
    key = os.urandom(32)
    data = _read_local_state(local_state)
    wrapped = DPAPI_PREFIX + _dpapi(key, protect=True)
    data.setdefault("os_crypt", {})["encrypted_key"] = base64.b64encode(wrapped).decode("ascii")
    local_state.parent.mkdir(parents=True, exist_ok=True)
    temporary = local_state.with_name(local_state.name + ".sheaf-tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    temporary.replace(local_state)
    log.info("os_crypt key created local_state=%s fingerprint=%s", local_state, fingerprint(key))
    return key


def fingerprint(key: bytes) -> str:
    """Short, non-reversible id for logs and for "same key?" checks."""
    return hashlib.sha256(key).hexdigest()[:12]


# ---------------------------------------------------------------------- passphrase wrap
def _kek(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, dklen=32, maxmem=128 * 1024 * 1024, **SCRYPT)


def wrap_key(key: bytes, passphrase: str) -> dict[str, object]:
    salt, nonce = os.urandom(16), os.urandom(NONCE)
    sealed = AESGCM(_kek(passphrase, salt)).encrypt(nonce, key, WRAP_AAD)
    return {
        "kdf": "scrypt",
        **SCRYPT,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "sealed": base64.b64encode(sealed).decode("ascii"),
    }


def unwrap_key(wrapped: dict, passphrase: str) -> bytes:
    try:
        salt = base64.b64decode(wrapped["salt"])
        nonce = base64.b64decode(wrapped["nonce"])
        sealed = base64.b64decode(wrapped["sealed"])
    except (KeyError, TypeError, ValueError) as error:
        raise OsCryptError("The archive's login key is damaged.") from error
    try:
        return AESGCM(_kek(passphrase, salt)).decrypt(nonce, sealed, WRAP_AAD)
    except InvalidTag as error:
        raise WrongPassphrase("The passphrase doesn't match this archive.") from error


# ---------------------------------------------------------------------- values
def decrypt_v10(key: bytes, value: bytes) -> bytes:
    return AESGCM(key).decrypt(value[3:3 + NONCE], value[3 + NONCE:], None)


def encrypt_v10(key: bytes, plaintext: bytes) -> bytes:
    nonce = os.urandom(NONCE)
    return V10 + nonce + AESGCM(key).encrypt(nonce, plaintext, None)


@dataclass(frozen=True)
class TranscodeStats:
    reencrypted: int = 0
    machine_bound: int = 0
    dropped: int = 0
    failed: int = 0

    def __add__(self, other: "TranscodeStats") -> "TranscodeStats":
        return TranscodeStats(*(a + b for a, b in zip(self.astuple(), other.astuple())))

    def astuple(self) -> tuple[int, int, int, int]:
        return (self.reencrypted, self.machine_bound, self.dropped, self.failed)


def _has_column(connection: sqlite3.Connection, table: str, column: str) -> bool:
    rows = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    return any(row[1] == column for row in rows)


def _transcode_column(
    connection: sqlite3.Connection, table: str, column: str, is_cookie: bool, old: bytes, new: bytes
) -> TranscodeStats:
    rows = connection.execute(f'SELECT rowid, "{column}" FROM "{table}"').fetchall()
    reencrypted = machine_bound = dropped = failed = 0
    for rowid, value in rows:
        blob = bytes(value or b"")
        if blob.startswith(V10):
            try:
                fresh = encrypt_v10(new, decrypt_v10(old, blob))
            except InvalidTag:
                failed += 1
                continue
            connection.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = ?', (fresh, rowid))
            reencrypted += 1
        elif blob.startswith(V20):
            machine_bound += 1
            # An undecryptable cookie only confuses the site; the browser would drop it anyway.
            if is_cookie:
                connection.execute(f'DELETE FROM "{table}" WHERE rowid = ?', (rowid,))
                dropped += 1
    return TranscodeStats(reencrypted, machine_bound, dropped, failed)


def transcode_profile(profile_dir: Path, old_key: bytes, new_key: bytes) -> TranscodeStats:
    """Re-encrypt every ``v10`` value in a (closed, copied) profile from ``old_key`` to ``new_key``."""
    total = TranscodeStats()
    for database, table, column, is_cookie in ENCRYPTED_COLUMNS:
        path = profile_dir / database
        if not path.is_file():
            continue
        try:
            with closing(sqlite3.connect(path, timeout=2)) as connection:
                if not _has_column(connection, table, column):
                    continue
                stats = _transcode_column(connection, table, column, is_cookie, old_key, new_key)
                connection.commit()
        except sqlite3.Error as error:
            log.warning("os_crypt transcode skipped db=%s table=%s error=%s", path, table, error)
            continue
        log.info("os_crypt transcode db=%s table=%s stats=%s", database, table, stats)
        total += stats
    return total


def count_machine_bound(profile_dir: Path) -> int:
    """``v20`` cookies (app-bound to this PC) in a profile; read-only, for the export report."""
    count = 0
    for database, table, column, is_cookie in ENCRYPTED_COLUMNS:
        path = profile_dir / database
        if not (is_cookie and path.is_file()):
            continue
        try:
            with closing(open_snapshot(path)) as connection:
                count += connection.execute(
                    f'SELECT COUNT(*) FROM "{table}" WHERE substr("{column}", 1, 3) = ?', (V20,)
                ).fetchone()[0]
        except sqlite3.Error as error:
            log.debug("os_crypt v20 count skipped db=%s error=%s", path, error)
    return count
