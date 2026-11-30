"""Centralised environment configuration with fail-fast validation.

Importing this module validates that required secrets are present and are not
the placeholders shipped in `.env.example`. This prevents the app from starting
with an insecure (forgeable JWT/HMAC) configuration.
"""

import os

from dotenv import load_dotenv

load_dotenv()

_PLACEHOLDER_SECRETS = {
    "",
    "REPLACE_WITH_STRONG_SECRET",
    "changeme",
    "secret",
    "change-me",
}


def _require_secret(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value in _PLACEHOLDER_SECRETS:
        raise RuntimeError(
            f"{name} is missing or still set to a placeholder. "
            "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    return value


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc


# Required secrets (validated at import time).
JWT_SECRET = _require_secret("JWT_SECRET")
HMAC_KEY = _require_secret("HMAC_KEY")

JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRY_MINUTES = _int_env("JWT_EXPIRY_MINUTES", 60)

# Comma-separated browser origins.
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")

# Demo accounts must be explicitly opted into. Production must leave this unset.
SEED_DEMO_ACCOUNTS = os.getenv("SEED_DEMO_ACCOUNTS", "0") == "1"


def validate() -> None:
    """Explicit hook called at application startup."""
    # Importing this module already enforces the secrets; this function exists
    # so callers can assert configuration in one place.
    if not JWT_SECRET or not HMAC_KEY:
        raise RuntimeError("JWT_SECRET and HMAC_KEY must be configured.")
