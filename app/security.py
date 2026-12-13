"""Time-based one-time passwords (TOTP, RFC 6238) for two-factor authentication (US-23).

Works with any authenticator app (Google Authenticator, Microsoft Authenticator, 1Password, ...).
Only the standard library is used, so there is no extra dependency.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

ISSUER = "Time Square"
STEP_SECONDS = 30
DIGITS = 6


def new_secret() -> str:
    """A random 160-bit secret, base32 encoded as authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp(secret: str, at: float | None = None) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    counter = int((time.time() if at is None else at) // STEP_SECONDS)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 10 ** DIGITS:0{DIGITS}d}"


def verify(secret: str, code: str, at: float | None = None) -> bool:
    """True when the code matches now, or one step (30 s) before or after (clock drift)."""
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != DIGITS or not secret:
        return False
    now = time.time() if at is None else at
    return any(hmac.compare_digest(totp(secret, now + drift * STEP_SECONDS), code) for drift in (-1, 0, 1))


def provisioning_uri(secret: str, account: str) -> str:
    """The otpauth:// link that the QR code on the set-up screen contains."""
    label = quote(f"{ISSUER}:{account}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&digits={DIGITS}&period={STEP_SECONDS}"


def format_secret(secret: str) -> str:
    """Groups of four characters, easier to type over by hand."""
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))
