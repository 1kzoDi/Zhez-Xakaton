"""Password hashing, opaque session token hashing, and login brute-force rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections import deque


def hash_password(password: str, iterations: int = 600_000) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a 16-byte cryptographic salt."""
    if not password:
        raise ValueError("Password must not be empty.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    dk_b64 = base64.urlsafe_b64encode(dk).decode("ascii")
    return f"pbkdf2_sha256${iterations}${salt_b64}${dk_b64}"


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a plaintext password against an encoded PBKDF2-HMAC-SHA256 hash in constant time."""
    try:
        algo, iter_str, salt_b64, dk_b64 = encoded_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dk_b64.encode("ascii"))
    except Exception:
        return False

    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


def generate_session_token() -> tuple[str, str]:
    """Generate a 256-bit opaque session token and its SHA-256 hex digest for DB storage."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_session_token(raw_token)
    return raw_token, token_hash


def hash_session_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest of a raw session token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class LoginRateLimiter:
    """Thread-safe sliding-window brute-force limiter keyed by client IP and username."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: int = 300,
        lockout_seconds: int = 300,
    ) -> None:
        self._max_attempts = max_attempts
        self._window = float(window_seconds)
        self._lockout = float(lockout_seconds)
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = {}
        self._locked_until: dict[str, float] = {}

    @staticmethod
    def _make_key(client_ip: str, username: str) -> tuple[str, str]:
        ip_key = f"ip:{client_ip}"
        acct_key = f"acct:{client_ip}:{username.strip().lower()}"
        return ip_key, acct_key

    def check_allowed(self, client_ip: str, username: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        ip_key, acct_key = self._make_key(client_ip, username)
        with self._lock:
            for key in (acct_key, ip_key):
                until = self._locked_until.get(key)
                if until is not None:
                    if now < until:
                        return False, max(1, int(round(until - now)))
                    self._locked_until.pop(key, None)
            return True, 0

    def record_failure(self, client_ip: str, username: str) -> None:
        now = time.monotonic()
        ip_key, acct_key = self._make_key(client_ip, username)
        with self._lock:
            # Account+IP threshold: max_attempts; IP-wide threshold: max_attempts * 3
            for key, limit in ((acct_key, self._max_attempts), (ip_key, self._max_attempts * 3)):
                dq = self._failures.setdefault(key, deque())
                cutoff = now - self._window
                while dq and dq[0] < cutoff:
                    dq.popleft()
                dq.append(now)
                if len(dq) >= limit:
                    self._locked_until[key] = now + self._lockout
                    dq.clear()

    def record_success(self, client_ip: str, username: str) -> None:
        _, acct_key = self._make_key(client_ip, username)
        with self._lock:
            self._failures.pop(acct_key, None)
            self._locked_until.pop(acct_key, None)
