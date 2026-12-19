"""Security primitives: password hashing, JWT issuance/verification, hashing utilities."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
import secrets
from typing import Any, Dict, Optional

import jwt

from app.core.config import get_settings

PBKDF2_ITERATIONS = 310_000
PBKDF2_ALGORITHM = "sha256"
MIN_PASSWORD_LENGTH = 12


def validate_password_strength(password: str) -> None:
    """Enforce strong password policy: >=12 chars, upper, lower, digit, and special char."""
    errors = []
    if len(password) < MIN_PASSWORD_LENGTH:
        errors.append(f"at least {MIN_PASSWORD_LENGTH} characters")
    if not re.search(r"[A-Z]", password):
        errors.append("an uppercase letter")
    if not re.search(r"[a-z]", password):
        errors.append("a lowercase letter")
    if not re.search(r"\d", password):
        errors.append("a number")
    if not re.search(r"[^A-Za-z0-9]", password):
        errors.append("a special character")
    if errors:
        raise ValueError("Password must contain " + ", ".join(errors) + ".")


def hash_password(password: str) -> str:
    """Hash a password using salted PBKDF2-HMAC-SHA256 (stdlib, FIPS-aligned)."""
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        PBKDF2_ALGORITHM,
        password.encode("utf-8"),
        bytes.fromhex(salt),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_{PBKDF2_ALGORITHM}${PBKDF2_ITERATIONS}${salt}${derived.hex()}"


def verify_password(plain_password: str, stored_hash: Optional[str]) -> bool:
    """Verify a password in constant time against a stored PBKDF2 hash."""
    if not stored_hash or not plain_password:
        return False
    try:
        scheme, iter_str, salt_hex, expected_hex = stored_hash.split("$", 3)
        if not scheme.startswith("pbkdf2_"):
            return False
        algorithm = scheme.replace("pbkdf2_", "", 1)
        iterations = int(iter_str)
        derived = hashlib.pbkdf2_hmac(
            algorithm,
            plain_password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            iterations,
        )
        return hmac.compare_digest(derived.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


def create_access_token(
    subject: str,
    email: str,
    extra_claims: Optional[Dict[str, Any]] = None,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Issue a signed HS256 JWT access token for local/hybrid authentication."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes))
    payload: Dict[str, Any] = {
        "sub": subject,
        "email": email,
        "iss": "evidenceiq-local",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "jti": secrets.token_hex(12),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and strictly verify a JWT token from local auth or Supabase Auth."""
    settings = get_settings()
    if not token or token.count(".") != 2:
        raise ValueError("Malformed authentication token.")

    # Inspect issuer unverified strictly to select the appropriate verification secret
    # in hybrid mode; signature verification is ALWAYS enforced below.
    unverified_iss = ""
    if settings.auth_mode == "hybrid":
        try:
            unverified = jwt.decode(token, options={"verify_signature": False})
            unverified_iss = str(unverified.get("iss") or "")
        except jwt.PyJWTError as exc:
            raise ValueError("Invalid authentication token structure.") from exc

    if settings.auth_mode == "supabase" or (
        settings.auth_mode == "hybrid" and "supabase" in unverified_iss and settings.supabase_jwt_secret
    ):
        if not settings.supabase_jwt_secret:
            raise ValueError("Supabase JWT verification secret is not configured.")
        return jwt.decode(
            token,
            settings.supabase_jwt_secret,
            algorithms=["HS256"],
            options={"verify_aud": False, "require": ["sub", "exp"]},
        )

    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "exp"]},
    )


def compute_sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def compute_sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned[:64] or f"org-{secrets.token_hex(4)}"
