import os
import threading

import psycopg2
from psycopg2 import pool
from dotenv import load_dotenv

load_dotenv()

# psycopg2 requires postgresql:// rather than postgres://
_raw_url = os.getenv("DATABASE_URL", "")
DATABASE_URL = _raw_url.replace("postgres://", "postgresql://", 1) if _raw_url else None

# Lazy singleton: created on first use so the app can still start
# even if DATABASE_URL is not yet injected at import time.
_pool = None
_pool_lock = threading.Lock()


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                if not DATABASE_URL:
                    raise RuntimeError(
                        "DATABASE_URL environment variable is not set."
                    )
                _pool = psycopg2.pool.SimpleConnectionPool(1, 10, DATABASE_URL)
    return _pool


def _healthy(conn) -> bool:
    """Cheap liveness probe so a stale pooled connection is never returned."""
    if conn is None or conn.closed:
        return False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
        conn.rollback()
        return True
    except Exception:
        return False


def get_connection():
    """Borrow a live connection from the pool, discarding broken ones."""
    pool_ = _get_pool()
    conn = pool_.getconn()
    if not _healthy(conn):
        try:
            pool_.putconn(conn, close=True)
        except Exception:
            pass
        conn = pool_.getconn()
    return conn


def release_connection(conn):
    """Return a connection to the pool, resetting any dangling transaction."""
    if conn is None:
        return
    try:
        pool_ = _get_pool()
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        return

    if conn.closed:
        try:
            pool_.putconn(conn, close=True)
        except Exception:
            pass
        return

    try:
        # Ensure no half-finished transaction leaks to the next borrower.
        conn.rollback()
    except Exception:
        try:
            pool_.putconn(conn, close=True)
        except Exception:
            pass
        return

    pool_.putconn(conn)


def test_connection():
    """Quick sanity check used at startup."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT version();")
        version = cur.fetchone()
        cur.close()
        return version[0]
    finally:
        release_connection(conn)
