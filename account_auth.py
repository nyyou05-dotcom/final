"""이 사이트 전용 계정의 가입, 비밀번호 검증, 로그인 제한."""
import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone


ITERATIONS = 600_000
USERNAME_PATTERN = re.compile(r"[a-z0-9_]{4,30}\Z")
MAX_FAILURES = 5
LOCK_MINUTES = 15


class UsernameTaken(ValueError):
    pass


def normalize_username(value):
    username = value.strip().lower()
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError("아이디는 4~30자로 입력하세요. 영문자와 숫자를 사용할 수 있으며, 기호는 밑줄(_)만 허용됩니다.")
    return username


def validate_password(password):
    if not 12 <= len(password) <= 128:
        raise ValueError("비밀번호는 12~128자로 입력하세요.")


def _encode(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def hash_password(password):
    validate_password(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${_encode(salt)}${_encode(digest)}"


def verify_password(password, stored):
    try:
        algorithm, count, salt, expected = stored.split("$")
        if algorithm != "pbkdf2_sha256" or not 600_000 <= int(count) <= 1_200_000:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _decode(salt), int(count))
        return hmac.compare_digest(actual, _decode(expected))
    except (ValueError, UnicodeError):
        return False


_DUMMY_HASH = hash_password("unused dummy password")


class Accounts:
    def __init__(self, database):
        self.db = database

    def register(self, username, password):
        username = normalize_username(username)
        password_hash = hash_password(password)
        account_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).isoformat()
        try:
            with self.db.connection() as conn:
                conn.execute(self.db._sql("""INSERT INTO accounts
                    (id,username,password_hash,created_at) VALUES (?,?,?,?)"""),
                    (account_id, username, password_hash, created_at))
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError) or getattr(exc, "sqlstate", None) == "23505":
                raise UsernameTaken("이미 사용 중인 아이디입니다.") from exc
            raise
        return account_id

    def login(self, username, password):
        try:
            username = normalize_username(username)
        except ValueError:
            verify_password(password, _DUMMY_HASH)
            return None
        now = datetime.now(timezone.utc)
        query = "SELECT id,password_hash,failed_attempts,locked_until FROM accounts WHERE username=?"
        if not self.db.local_demo:
            query += " FOR UPDATE"
        with self.db.connection() as conn:
            row = conn.execute(self.db._sql(query), (username,)).fetchone()
            if row is None:
                verify_password(password, _DUMMY_HASH)
                return None
            account_id, stored, failures, locked_until = row
            if locked_until and datetime.fromisoformat(locked_until) > now:
                return None
            if verify_password(password, stored):
                conn.execute(self.db._sql("""UPDATE accounts SET failed_attempts=0,
                    locked_until=NULL WHERE id=?"""), (account_id,))
                return account_id
            failures += 1
            lock = (now + timedelta(minutes=LOCK_MINUTES)).isoformat() if failures >= MAX_FAILURES else None
            conn.execute(self.db._sql("""UPDATE accounts SET failed_attempts=?,
                locked_until=? WHERE id=?"""),
                (0 if lock else failures, lock, account_id))
            return None

    def change_password(self, account_id, current_password, new_password):
        password_hash = hash_password(new_password)
        query = "SELECT password_hash FROM accounts WHERE id=?"
        if not self.db.local_demo:
            query += " FOR UPDATE"
        with self.db.connection() as conn:
            row = conn.execute(self.db._sql(query), (account_id,)).fetchone()
            if not row or not verify_password(current_password, row[0]):
                return False
            conn.execute(self.db._sql("""UPDATE accounts SET password_hash=?,
                failed_attempts=0, locked_until=NULL WHERE id=?"""),
                (password_hash, account_id))
            return True

