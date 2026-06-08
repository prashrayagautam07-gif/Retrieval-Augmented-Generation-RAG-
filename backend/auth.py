# auth.py — Authentication using Google OAuth + JWT session tokens
#
# Flow:
#   1. Frontend shows Google "Sign In" button (Google Identity Services)
#   2. User clicks it → Google returns a credential token (id_token)
#   3. Frontend sends id_token to /auth/google
#   4. Backend verifies it with Google, creates/updates user in SQLite
#   5. Backend returns a JWT session token
#   6. Frontend stores JWT in localStorage and sends it with every API request

import logging
import sqlite3
import datetime
from pathlib import Path

import jwt
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from config import GOOGLE_CLIENT_ID, JWT_SECRET, JWT_ALGORITHM, JWT_EXPIRE_HOURS

logger = logging.getLogger(__name__)

# ── SQLite User Store ─────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent / "users.db"
_security = HTTPBearer(auto_error=False)


def _get_db():
    """Open a connection to the users SQLite database."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the users table if it doesn't exist."""
    with _get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id          TEXT PRIMARY KEY,
                email       TEXT UNIQUE NOT NULL,
                name        TEXT,
                picture     TEXT,
                created_at  TEXT DEFAULT (datetime('now'))
            )
        """)
        conn.commit()
    logger.info("✅ User database initialized.")


def get_or_create_user(google_id: str, email: str, name: str, picture: str) -> dict:
    """Insert a new user or update their profile on login. Returns user dict."""
    with _get_db() as conn:
        conn.execute("""
            INSERT INTO users (id, email, name, picture)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name    = excluded.name,
                picture = excluded.picture
        """, (google_id, email, name, picture))
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (google_id,)).fetchone()
        return dict(row)


# ── JWT Helpers ───────────────────────────────────────────────────────────────

def create_access_token(user: dict) -> str:
    """Create a signed JWT token for the given user."""
    expires = datetime.datetime.utcnow() + datetime.timedelta(hours=JWT_EXPIRE_HOURS)
    payload = {
        "sub": user["id"],
        "email": user["email"],
        "name": user["name"],
        "picture": user.get("picture", ""),
        "exp": expires,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode and verify a JWT. Raises HTTPException on failure."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired. Please sign in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token. Please sign in again.")


# ── FastAPI Dependency ────────────────────────────────────────────────────────

def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
) -> dict:
    """
    FastAPI dependency — inject this into any protected route.
    Returns the decoded user payload dict.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated. Please sign in.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials)


# ── Google Token Verification ─────────────────────────────────────────────────

def verify_google_token(credential: str) -> dict:
    """
    Verify the Google ID token and return user info.
    Returns dict with: sub, email, name, picture.
    """
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=500,
            detail="GOOGLE_CLIENT_ID is not configured. Please add it to your .env file."
        )
    try:
        id_info = id_token.verify_oauth2_token(
            credential,
            google_requests.Request(),
            GOOGLE_CLIENT_ID,
            clock_skew_in_seconds=600,
        )
        return {
            "sub": id_info["sub"],
            "email": id_info.get("email", ""),
            "name": id_info.get("name", ""),
            "picture": id_info.get("picture", ""),
        }
    except ValueError as e:
        logger.warning("Google token verification failed: %s", e)
        raise HTTPException(status_code=401, detail=f"Invalid Google token: {e}")
