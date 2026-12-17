import base64
import hashlib
import hmac
import secrets
import time
from fastapi import Depends, HTTPException, Request
from .config import settings as s
from .db import engine, one

COOKIE = "cv_session"
TTL = 8 * 60 * 60

def hash_password(password):
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$" + salt.hex() + "$" + digest.hex()

def verify_password(password, stored):
    try:
        kind, salt, target = stored.split("$")
        if kind != "scrypt":
            return False
        computed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(computed, bytes.fromhex(target))
    except (ValueError, AttributeError):
        return False

def token_for(user_id):
    if len(s.secret) < 32:
        raise RuntimeError("Run owner setup to generate APP_SECRET.")
    value = f"{user_id}.{int(time.time()) + TTL}.{secrets.token_hex(16)}"
    return value + "." + hmac.new(s.secret.encode(), value.encode(), hashlib.sha256).hexdigest()

def decode_token(token):
    try:
        body, sig = token.rsplit(".", 1)
        if len(s.secret) < 32 or not hmac.compare_digest(sig, hmac.new(s.secret.encode(), body.encode(), hashlib.sha256).hexdigest()):
            return None
        uid, expiry, _ = body.split(".")
        return int(uid) if int(expiry) > time.time() else None
    except (ValueError, AttributeError):
        return None

def current_user(request: Request):
    uid = decode_token(request.cookies.get(COOKIE, ""))
    if uid is None:
        raise HTTPException(401, "Please sign in.")
    with engine.connect() as c:
        user = one(c, "SELECT id,full_name,email,role FROM app_users WHERE id=:id AND is_active=1", id=uid)
    if not user:
        raise HTTPException(401, "Invalid session.")
    return user

def editor(user=Depends(current_user)):
    if user["role"] not in {"owner", "reviewer"}:
        raise HTTPException(403, "Review access required.")
    return user

def owner(user=Depends(current_user)):
    if user["role"] != "owner":
        raise HTTPException(403, "Owner access required.")
    return user
