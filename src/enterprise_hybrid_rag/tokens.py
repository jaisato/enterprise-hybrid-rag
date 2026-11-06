"""High-entropy bearer credentials; only their digest belongs in the database."""

import hashlib
import re
import secrets

TOKEN_PATTERN = re.compile(r"ehr_[A-Za-z0-9_-]{43}\Z")


def generate_token() -> str:
    return "ehr_" + secrets.token_urlsafe(32)


def token_digest(token: str) -> bytes:
    if TOKEN_PATTERN.fullmatch(token) is None:
        raise ValueError("Invalid bearer credential")
    return hashlib.sha256(token.encode("ascii")).digest()
