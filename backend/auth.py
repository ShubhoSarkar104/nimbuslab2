import base64
import hashlib
import hmac
import json
import time
from fastapi import Header, HTTPException
from config import JWT_SECRET

def hash_password(password: str) -> str:
    salt = "nimbuslab-salt-v1"
    return hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()

def verify_password(password: str, password_hash: str) -> bool:
    return hmac.compare_digest(hash_password(password), password_hash)

def create_token(payload: dict, ttl_seconds: int = 86400) -> str:
    body = {**payload, "exp": int(time.time()) + ttl_seconds}
    raw = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    sig = hmac.new(JWT_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"

def decode_token(token: str) -> dict:
    try:
        raw, sig = token.split(".", 1)
        expected = hmac.new(JWT_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise ValueError("bad signature")
        padded = raw + "=" * (-len(raw) % 4)
        body = json.loads(base64.urlsafe_b64decode(padded).decode())
        if body.get("exp", 0) < int(time.time()):
            raise ValueError("expired")
        return body
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

def get_current_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    return decode_token(authorization.split(" ", 1)[1].strip())
