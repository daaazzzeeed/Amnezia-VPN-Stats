import getpass
import hashlib
import hmac
import math
import secrets
import sys
import threading
import time
from collections import OrderedDict

from .storage import database

MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 256
PASSWORD_ITERATIONS = 600_000
SESSION_SECONDS = 14 * 86400
ATTEMPT_WINDOW = 300
ATTEMPTS_PER_WINDOW = 8
MAX_TRACKED_ADDRESSES = 512


def valid_new_password(password):
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH


def password_hash(password, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def new_password_record(password):
    salt = secrets.token_bytes(16)
    return salt, password_hash(password, salt, PASSWORD_ITERATIONS), PASSWORD_ITERATIONS


def session_hash(token):
    return hashlib.sha256(token.encode("ascii")).digest()


class AuthStore:
    def __init__(self, path):
        self.path = path

    def password_record(self):
        if not self.path.is_file():
            raise ValueError("Dashboard password has not been set. Run main.py --set-password.")
        with database(self.path) as db:
            record = db.execute("SELECT salt, digest, iterations FROM password WHERE id = 1").fetchone()
        if record is None:
            raise ValueError("Dashboard password has not been set. Run main.py --set-password.")
        return record

    def verify_password(self, password):
        if not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
            return None
        record = self.password_record()
        salt, digest, iterations = record
        candidate = password_hash(password, salt, iterations)
        return digest if hmac.compare_digest(candidate, digest) else None

    def reset_password(self, password):
        record = new_password_record(password)
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        with database(self.path) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS password (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    salt BLOB NOT NULL,
                    digest BLOB NOT NULL,
                    iterations INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token BLOB PRIMARY KEY NOT NULL,
                    expires INTEGER NOT NULL
                );
            """)
            db.execute("""
                INSERT INTO password (id, salt, digest, iterations) VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    salt=excluded.salt, digest=excluded.digest, iterations=excluded.iterations
            """, record)
            db.execute("DELETE FROM sessions")

    def login(self, password):
        digest = self.verify_password(password)
        if digest is None:
            return None
        now = int(time.time())
        token = secrets.token_urlsafe(32)
        with database(self.path) as db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            inserted = db.execute("""
                INSERT INTO sessions (token, expires)
                SELECT ?, ? FROM password WHERE id = 1 AND digest = ?
            """, (session_hash(token), now + SESSION_SECONDS, digest)).rowcount
        return token if inserted else None

    def has_session(self, token):
        if not token:
            return False
        with database(self.path) as db:
            return db.execute(
                "SELECT 1 FROM sessions WHERE token = ? AND expires > ?",
                (session_hash(token), int(time.time())),
            ).fetchone() is not None

    def change_password(self, token, current, password):
        digest = self.verify_password(current)
        if digest is None:
            return None
        replacement = new_password_record(password)
        now = int(time.time())
        new_token = secrets.token_urlsafe(32)
        with database(self.path) as db:
            updated = db.execute("""
                UPDATE password SET salt = ?, digest = ?, iterations = ?
                WHERE id = 1 AND digest = ? AND EXISTS (
                    SELECT 1 FROM sessions WHERE token = ? AND expires > ?
                )
            """, (*replacement, digest, session_hash(token), now)).rowcount
            if not updated:
                return None
            db.execute("DELETE FROM sessions")
            db.execute(
                "INSERT INTO sessions (token, expires) VALUES (?, ?)",
                (session_hash(new_token), now + SESSION_SECONDS),
            )
        return new_token

    def logout(self, token):
        if token:
            with database(self.path) as db:
                db.execute("DELETE FROM sessions WHERE token = ?", (session_hash(token),))


class LoginAttempts:
    def __init__(self):
        self._attempts = OrderedDict()
        self._lock = threading.Lock()
        self.workers = threading.BoundedSemaphore(2)

    def reserve(self, address):
        now = time.monotonic()
        with self._lock:
            expires, count = self._attempts.get(address, (0, 0))
            if expires <= now:
                expires, count = now + ATTEMPT_WINDOW, 0
            if count >= ATTEMPTS_PER_WINDOW:
                return math.ceil(expires - now)
            self._attempts[address] = expires, count + 1
            self._attempts.move_to_end(address)
            if len(self._attempts) > MAX_TRACKED_ADDRESSES:
                self._attempts.popitem(last=False)
        return 0

    def clear(self, address):
        with self._lock:
            self._attempts.pop(address, None)


def set_dashboard_password(store):
    if sys.stdin.isatty():
        password = getpass.getpass("New dashboard password: ")
        if password != getpass.getpass("Repeat password: "):
            raise ValueError("Passwords do not match.")
    else:
        password = sys.stdin.readline(MAX_PASSWORD_LENGTH + 3).rstrip("\r\n")
    if not valid_new_password(password):
        raise ValueError(f"Use between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters.")
    store.reset_password(password)
