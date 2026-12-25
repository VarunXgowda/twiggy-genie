"""Argon2id password hashing and constant-time verification."""

from __future__ import annotations

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

_HASHER = PasswordHasher(type=Type.ID)
# Used when an account does not exist so verification timing stays uniform.
_DUMMY_HASH: str = _HASHER.hash("twiggy-dummy-password-for-timing-equalization")


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long.")
    return _HASHER.hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    if len(password) > MAX_PASSWORD_LENGTH:
        return False
    target_hash = stored_hash if stored_hash else _DUMMY_HASH
    try:
        matched = _HASHER.verify(target_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return bool(matched and stored_hash is not None)
