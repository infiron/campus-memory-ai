import base64
import hashlib
import hmac
import json
import time
from typing import Literal
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session
from .config import settings
from .database import get_db
from .models import User


RoleName = Literal["reader", "contributor", "reviewer", "admin", "super_admin"]
DEMO_SUPER_ADMIN_USERNAME = "super_admin_demo"


def demo_super_admin_enabled() -> bool:
    return settings.seed_demo_data and settings.app_env.lower() != "production"


def user_can_sign_in(user: User) -> bool:
    return (user.active and not user.password_setup_pending
            and (user.username != DEMO_SUPER_ADMIN_USERNAME or demo_super_admin_enabled()))


def has_role(user: User, *roles: RoleName) -> bool:
    assigned = set(user.roles or ())
    if "super_admin" in assigned:
        assigned.add("admin")
    return bool(assigned.intersection(roles))


def can_manage_account_status(actor: User, target: User) -> bool:
    return (actor.id != target.id and not has_role(target, "super_admin")
            and has_role(actor, "admin") and (has_role(actor, "super_admin") or not has_role(target, "admin")))


def editable_roles_for(actor: User, target: User) -> list[RoleName]:
    editable: list[RoleName] = ["reader", "contributor", "reviewer"]
    if actor.id != target.id and has_role(actor, "super_admin") and not has_role(target, "super_admin"):
        editable.append("admin")
    return editable


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or __import__('secrets').token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
    return base64.urlsafe_b64encode(salt).decode().rstrip("=") + "$" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def verify_password(password: str, encoded: str) -> bool:
    try:
        salt_s, digest_s = encoded.split("$", 1)
        pad = lambda s: s + "=" * (-len(s) % 4)
        salt, expected = base64.urlsafe_b64decode(pad(salt_s)), base64.urlsafe_b64decode(pad(digest_s))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def issue_token(user: User) -> str:
    payload = {
        "sub": user.id, "sv": user.session_version,
        "exp": int(time.time()) + settings.token_ttl_hours * 3600,
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = _b64(hmac.new(settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())
    return body + "." + signature


def decode_token(token: str) -> dict:
    try:
        body, signature = token.split(".", 1)
        expected = _b64(hmac.new(settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        pad = lambda s: s + "=" * (-len(s) % 4)
        payload = json.loads(base64.urlsafe_b64decode(pad(body)))
        if int(payload.get("exp", 0)) < int(time.time()):
            raise ValueError("expired")
        return payload
    except Exception as exc:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录") from exc


def get_current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="此操作需要登录")
    payload = decode_token(authorization[7:])
    user = db.get(User, int(payload["sub"]))
    if not user or not user_can_sign_in(user):
        raise HTTPException(status_code=401, detail="用户不存在或已停用")
    if payload.get("sv", 0) != user.session_version:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    return user


def get_optional_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User | None:
    if not authorization:
        return None
    try:
        return get_current_user(authorization, db)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        return None


def require_roles(*roles: RoleName):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if not has_role(user, *roles):
            raise HTTPException(status_code=403, detail=f"需要以下角色之一：{'、'.join(roles)}")
        return user
    return dependency


def serialize_user(user: User) -> dict:
    return {"id": user.id, "username": user.username, "display_name": user.display_name, "roles": user.roles, "active": user.active}
