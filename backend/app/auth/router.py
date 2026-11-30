import logging

import bcrypt
from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional

from app.db.database import get_connection, release_connection
from app.auth.jwt import create_token, require_roles
from app.security import is_rate_limited, reset_rate_limit

logger = logging.getLogger("faceattend.auth")

router = APIRouter(prefix="/auth", tags=["auth"])

# -- Rate limiting ----------------------------------------------
LOGIN_ATTEMPT_LIMIT = 10      # attempts
LOGIN_WINDOW_SECONDS = 300     # per 5 minutes, per IP + email
LOGIN_IP_LIMIT = 100           # broader per-IP ceiling against spraying
REGISTER_ATTEMPT_LIMIT = 30
REGISTER_WINDOW_SECONDS = 300


def _validate_password_bytes(value: str) -> str:
    if len(value.encode('utf-8')) > 72:
        raise ValueError('Password must be at most 72 bytes')
    return value


def _validate_password_strength(value: str) -> str:
    _validate_password_bytes(value)
    if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
        raise ValueError('Password must contain both letters and numbers')
    return value


# -- Request / Response Models ----------------------------------

class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator('password')
    def validate_password_bytes(cls, value: str) -> str:
        return _validate_password_bytes(value)

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)

    @field_validator('password')
    def validate_password_bytes(cls, value: str) -> str:
        return _validate_password_strength(value)
    full_name: str = Field(..., max_length=200)
    role: str = Field(..., pattern="^(admin|lecturer|student)$")
    linked_matric: Optional[str] = None   # required only for student role

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    full_name: str


# -- Helpers ----------------------------------------------------

def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()

def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# -- Routes ----------------------------------------------------

@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, request: Request):
    email = req.email.strip().lower()
    client_ip = _client_ip(request)
    rate_key = f"login:{client_ip}:{email}"
    ip_key = f"login-ip:{client_ip}"
    if (
        is_rate_limited(ip_key, limit=LOGIN_IP_LIMIT, window_seconds=LOGIN_WINDOW_SECONDS)
        or is_rate_limited(rate_key, limit=LOGIN_ATTEMPT_LIMIT, window_seconds=LOGIN_WINDOW_SECONDS)
    ):
        raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try again later.")

    try:
        conn = get_connection()
    except Exception:
        logger.exception("Login failed: database connection error")
        raise HTTPException(status_code=503, detail="Service temporarily unavailable.")

    try:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT id, email, password_hash, role, full_name, linked_matric "
                "FROM users WHERE LOWER(email) = %s",
                (email,)
            )
        except Exception:
            logger.exception("Login query failed")
            raise HTTPException(status_code=500, detail="Could not complete sign-in.")

        row = cur.fetchone()
        cur.close()

        # Deliberately generic message: never reveal whether the account exists.
        if not row or not verify_password(req.password, row[2]):
            logger.info("Failed login attempt for %s from %s", email, client_ip)
            raise HTTPException(status_code=401, detail="Invalid email or password")

        user_id, email, _, role, full_name, linked_matric = row

        token = create_token({
            "sub":           str(user_id),
            "email":         email,
            "role":          role,
            "full_name":     full_name,
            "matric_number": linked_matric,
        })
        reset_rate_limit(rate_key)

        return TokenResponse(access_token=token, role=role, full_name=full_name)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unexpected login error")
        raise HTTPException(status_code=500, detail="Could not complete sign-in.")
    finally:
        try:
            release_connection(conn)
        except Exception:
            pass


@router.post("/register", status_code=201)
def register(
    req: RegisterRequest,
    request: Request,
    actor: dict = Depends(require_roles("admin"))    # only admin can create users
):
    """Admin-only: create a new user account (lecturer or student login)."""
    rate_key = f"register:{_client_ip(request)}"
    if is_rate_limited(rate_key, limit=REGISTER_ATTEMPT_LIMIT, window_seconds=REGISTER_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="Too many requests. Try again later.")

    if req.role == "student" and not req.linked_matric:
        raise HTTPException(status_code=400, detail="linked_matric is required for student accounts")

    conn = get_connection()
    try:
        email = str(req.email).strip().lower()
        cur = conn.cursor()

        # Prevent duplicate emails
        cur.execute("SELECT id FROM users WHERE LOWER(email) = %s", (email,))
        if cur.fetchone():
            raise HTTPException(status_code=409, detail="Email already registered")

        pw_hash = hash_password(req.password)

        cur.execute(
            """INSERT INTO users (email, password_hash, role, full_name, linked_matric)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (email, pw_hash, req.role, req.full_name, req.linked_matric)
        )
        new_id = cur.fetchone()[0]
        conn.commit()
        cur.close()

        return {"id": new_id, "email": email, "role": req.role, "full_name": req.full_name}
    except HTTPException:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        logger.exception("User registration failed")
        raise HTTPException(status_code=500, detail="Could not create account.")
    finally:
        release_connection(conn)


@router.get("/me")
def me(user: dict = Depends(require_roles("admin", "lecturer", "student"))):
    """Return the current user's decoded token payload."""
    return user
