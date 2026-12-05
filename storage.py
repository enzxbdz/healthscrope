"""CSV-backed storage for accounts, the admin code and health records.

No GUI code lives here. Files are written atomically (write a temporary file,
then replace the original) so a crash cannot leave a half-written CSV.

Passwords and the admin code are never stored in plain text: they are hashed
with PBKDF2-HMAC-SHA256 and a random per-secret salt (standard library only).
"""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import os
import re
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .assessment import Assessment, HealthInput
from .errors import HealthScopeError

PBKDF2_ITERATIONS = 600_000  # read at call time so tests can lower it
_HASH_PREFIX = "pbkdf2_sha256"
_MAX_ACCEPTED_ITERATIONS = 10_000_000  # refuse absurd values from a tampered file

USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,32}")
PASSWORD_MIN, PASSWORD_MAX = 8, 128
ADMIN_CODE_MIN = 8

USER_FIELDS = ["Username", "PasswordHash"]
RECORD_FIELDS = [
    "Owner",
    "Full Name",
    "Age",
    "Blood Pressure",
    "Height",
    "Weight",
    "Temperature",
    "BMI",
    "Health Status",
    "Last Updated",
]


# --- Password hashing --------------------------------------------------------

def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str) -> str:
    """Return ``pbkdf2_sha256$iterations$salt$hash`` for ``password``."""
    iterations = PBKDF2_ITERATIONS
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "$".join([_HASH_PREFIX, str(iterations), _b64(salt), _b64(digest)])


def _is_hashed(stored: str) -> bool:
    return stored.startswith(_HASH_PREFIX + "$")


def verify_password(password: str, stored: str) -> bool:
    """True if ``password`` matches a value produced by :func:`hash_password`."""
    try:
        prefix, iterations_text, salt_b64, digest_b64 = stored.split("$")
        if prefix != _HASH_PREFIX:
            return False
        iterations = int(iterations_text)
        if not 1 <= iterations <= _MAX_ACCEPTED_ITERATIONS:
            return False
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(digest_b64, validate=True)
    except ValueError:  # includes binascii.Error and wrong field count
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


# --- Credential validation ---------------------------------------------------

def validate_username(username: str) -> str:
    """Return the trimmed username or raise ``HealthScopeError`` (E101)."""
    cleaned = (username or "").strip()
    if not USERNAME_PATTERN.fullmatch(cleaned):
        raise HealthScopeError(
            "E101",
            "Username must be 3-32 characters: letters, digits, underscore, "
            "period or hyphen.",
        )
    return cleaned


def validate_password(password: str) -> str:
    """Return ``password`` unchanged or raise ``HealthScopeError`` (E102)."""
    if not PASSWORD_MIN <= len(password or "") <= PASSWORD_MAX:
        raise HealthScopeError(
            "E102",
            f"Password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters long.",
        )
    return password


# --- File helpers ------------------------------------------------------------

def _read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _write_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, str]]) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    _atomic_write_text(path, buffer.getvalue())


def _same(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


# --- Accounts ----------------------------------------------------------------

class UserStore:
    """User accounts in ``users.csv`` (header: ``Username,PasswordHash``)."""

    def __init__(self, path):
        self.path = Path(path)

    def _load(self) -> List[Dict[str, str]]:
        rows = []
        for row in _read_csv(self.path):
            username = (row.get("Username") or "").strip()
            # Older files used a "Password" column holding plain text.
            secret = row.get("PasswordHash") or row.get("Password") or ""
            if username:
                rows.append({"Username": username, "PasswordHash": secret})
        return rows

    def _save(self, rows: List[Dict[str, str]]) -> None:
        _write_csv(self.path, USER_FIELDS, rows)

    def usernames(self) -> List[str]:
        return [row["Username"] for row in self._load()]

    def exists(self, username: str) -> bool:
        return any(_same(row["Username"], username.strip()) for row in self._load())

    def create(self, username: str, password: str) -> str:
        """Create an account. Raises E101, E102 or E103."""
        username = validate_username(username)
        validate_password(password)
        rows = self._load()
        if any(_same(row["Username"], username) for row in rows):
            raise HealthScopeError("E103", "Username already exists.")
        rows.append({"Username": username, "PasswordHash": hash_password(password)})
        self._save(rows)
        return username

    def authenticate(self, username: str, password: str) -> str:
        """Return the stored username on success, else raise E104.

        An account whose password is still stored as plain text (written by
        the original prototype) is upgraded to a hash on its first
        successful login.
        """
        wanted = (username or "").strip()
        rows = self._load()
        for row in rows:
            if not _same(row["Username"], wanted):
                continue
            stored = row["PasswordHash"]
            if _is_hashed(stored):
                matched = verify_password(password, stored)
            else:
                matched = hmac.compare_digest(
                    stored.encode("utf-8"), password.encode("utf-8")
                )
                if matched:
                    row["PasswordHash"] = hash_password(password)
                    self._save(rows)
            if matched:
                return row["Username"]
            break
        raise HealthScopeError("E104", "Invalid username or password.")

    def delete(self, username: str) -> bool:
        """Remove an account. Returns False if it did not exist."""
        rows = self._load()
        kept = [row for row in rows if not _same(row["Username"], username.strip())]
        if len(kept) == len(rows):
            return False
        self._save(kept)
        return True


class AdminAuth:
    """The admin code, stored only as a hash in ``admin.hash``."""

    def __init__(self, path):
        self.path = Path(path)

    def _stored(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return ""

    def is_configured(self) -> bool:
        return bool(self._stored())

    def set_code(self, code: str) -> None:
        if not ADMIN_CODE_MIN <= len(code or "") <= PASSWORD_MAX:
            raise HealthScopeError(
                "E105",
                f"Admin code must be {ADMIN_CODE_MIN}-{PASSWORD_MAX} characters long.",
            )
        _atomic_write_text(self.path, hash_password(code) + "\n")

    def verify(self, code: str) -> bool:
        stored = self._stored()
        return bool(stored) and verify_password(code or "", stored)


# --- Health records ----------------------------------------------------------

class RecordStore:
    """Health records in ``health_data.csv``.

    Every record belongs to the account (``Owner``) that saved it, and is
    unique per (owner, full name). Records from the original prototype have
    no owner; they load with an empty owner and are visible to the admin only.
    """

    def __init__(self, path):
        self.path = Path(path)

    def _load(self) -> List[Dict[str, str]]:
        rows = []
        for row in _read_csv(self.path):
            record = {name: (row.get(name) or "") for name in RECORD_FIELDS}
            if record["Full Name"].strip():
                rows.append(record)
        return rows

    def _save(self, rows: List[Dict[str, str]]) -> None:
        _write_csv(self.path, RECORD_FIELDS, rows)

    @staticmethod
    def _matches(row: Dict[str, str], owner: str, full_name: str) -> bool:
        return _same(row["Owner"], owner) and _name_key(row["Full Name"]) == _name_key(full_name)

    def upsert(self, owner: str, data: HealthInput, result: Assessment) -> bool:
        """Create or replace the record. Returns True if it was newly created."""
        record = {
            "Owner": owner,
            "Full Name": data.full_name,
            "Age": str(data.age),
            "Blood Pressure": str(data.blood_pressure),
            "Height": str(data.height),
            "Weight": str(data.weight),
            "Temperature": str(data.temperature),
            "BMI": f"{result.bmi:.1f}",
            "Health Status": result.status,
            "Last Updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        rows = self._load()
        for index, row in enumerate(rows):
            if self._matches(row, owner, data.full_name):
                rows[index] = record
                self._save(rows)
                return False
        rows.append(record)
        self._save(rows)
        return True

    def find(self, owner: str, full_name: str) -> Optional[Dict[str, str]]:
        for row in self._load():
            if self._matches(row, owner, full_name):
                return row
        return None

    def list_records(self, owner: Optional[str] = None) -> List[Dict[str, str]]:
        """All records, or only those owned by ``owner``."""
        rows = self._load()
        if owner is None:
            return rows
        return [row for row in rows if _same(row["Owner"], owner)]

    def delete(self, owner: str, full_name: str) -> bool:
        rows = self._load()
        kept = [row for row in rows if not self._matches(row, owner, full_name)]
        if len(kept) == len(rows):
            return False
        self._save(kept)
        return True

    def delete_all_for_owner(self, owner: str) -> int:
        """Remove every record owned by ``owner``; returns how many."""
        rows = self._load()
        kept = [row for row in rows if not _same(row["Owner"], owner)]
        removed = len(rows) - len(kept)
        if removed:
            self._save(kept)
        return removed
