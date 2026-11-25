import hashlib
import hmac
import secrets
from datetime import timedelta

from beta.db import now, put


def password_hash(password, salt=None):
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    salt = salt or secrets.token_hex(16)
    value = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
    return salt + ":" + value


def verify(password, encoded):
    try:
        return hmac.compare_digest(password_hash(password, encoded.split(":")[0]), encoded)
    except ValueError:
        return False


def issue(db, user):
    token = secrets.token_urlsafe(40)
    put(db, "login", {"expires": (now() + timedelta(hours=8)).isoformat()}, owner=user.id,
        id=hashlib.sha256(token.encode()).hexdigest())
    return token
