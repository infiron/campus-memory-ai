import base64
import hashlib
import hmac
from datetime import timedelta
from secrets import token_urlsafe
import re
from typing import Literal
from fastapi import Depends, Header, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from .config import settings
from .database import get_db
from .models import AuthSession, User, utcnow


RoleName = Literal["ordinary_user", "reviewer", "admin", "super_admin"]
RoleInput = Literal["ordinary_user", "reader", "contributor", "reviewer", "admin", "super_admin"]
STAFF_ROLES = {"reviewer", "admin", "super_admin"}
LEGACY_ROLES = {"reader", "contributor"}
KNOWN_ROLES = STAFF_ROLES | LEGACY_ROLES | {"ordinary_user"}


def resolve_roles(stored_roles: object) -> set[RoleName]:
    if not isinstance(stored_roles, list) or not stored_roles or any(
        not isinstance(role, str) or role not in KNOWN_ROLES for role in stored_roles
    ):
        return set()
    assigned = set(stored_roles)
    staff = assigned & STAFF_ROLES
    if {"ordinary_user", "contributor"} & assigned or (not staff and "reader" in assigned):
        staff.add("ordinary_user")
    return staff


def compatibility_roles(roles: set[RoleName], previous: list[str] | tuple[str, ...] = ()) -> list[str]:
    stored = roles & STAFF_ROLES
    if "ordinary_user" in roles:
        stored.add("reader")
        if stored & STAFF_ROLES or "contributor" in previous:
            stored.add("contributor")
    return sorted(stored)


DEMO_SUPER_ADMIN_USERNAME = "super_admin_demo"
DEMO_ACCOUNTS = {
    "reader_demo": ("查询者", ["reader"]),
    "contributor_demo": ("贡献者", ["reader", "contributor"]),
    "reviewer_demo": ("审核员", ["reader", "reviewer"]),
    "admin_demo": ("管理员", ["reader", "admin", "reviewer"]),
    DEMO_SUPER_ADMIN_USERNAME: ("超级管理员", ["reader", "super_admin"]),
}
DEMO_USERNAMES = frozenset(DEMO_ACCOUNTS)


def demo_accounts_enabled() -> bool:
    return settings.seed_demo_data and settings.app_env.lower() in {"development", "test"}


def identity_allowed(username: str) -> bool:
    return username.casefold() not in DEMO_USERNAMES or demo_accounts_enabled()


def user_can_sign_in(user: User) -> bool:
    return (user.active and not user.password_setup_pending and identity_allowed(user.username)
            and bool(resolve_roles(user.roles)))


def has_role(user: User, *roles: RoleName) -> bool:
    assigned = resolve_roles(user.roles)
    if "super_admin" in assigned:
        assigned.add("admin")
    return bool(assigned.intersection(roles))


def can_manage_account_status(actor: User, target: User) -> bool:
    return (bool(resolve_roles(target.roles)) and actor.id != target.id and not has_role(target, "super_admin")
            and has_role(actor, "admin") and (has_role(actor, "super_admin") or not has_role(target, "admin")))


def editable_roles_for(actor: User, target: User) -> list[RoleName]:
    if not resolve_roles(target.roles):
        return []
    editable: list[RoleName] = ["ordinary_user", "reviewer"]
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


def last_usable_administrator(db: Session, target: User) -> bool:
    if demo_accounts_enabled():
        return False

    def usable(user):
        if (user.username.casefold() in DEMO_USERNAMES or not user_can_sign_in(user)
                or not has_role(user, "admin")):
            return False
        return re.fullmatch(r"[A-Za-z0-9_-]{22}\$[A-Za-z0-9_-]{43}", user.password_hash or "") is not None

    return usable(target) and not any(usable(user) for user in db.scalars(
        select(User).where(User.id != target.id, User.active.is_(True), User.password_setup_pending.is_(False))))


def _session_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def issue_token(db: Session, user: User) -> str:
    now = utcnow()
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    token = token_urlsafe(32)
    db.add(AuthSession(token_digest=_session_digest(token), user_id=user.id,
                       session_version=user.session_version, expires_at=now + timedelta(hours=settings.token_ttl_hours)))
    return token


def get_current_session(authorization: str | None = Header(default=None),
                        db: Session = Depends(get_db)) -> AuthSession:
    if authorization is None:
        raise HTTPException(401, "此操作需要登录")
    if re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", authorization):
        session = db.get(AuthSession, _session_digest(authorization[7:]))
        if session and session.expires_at > utcnow():
            user = db.get(User, session.user_id)
            if user and user_can_sign_in(user) and user.session_version == session.session_version:
                return session
    raise HTTPException(401, "登录已失效，请重新登录")


def get_current_user(session: AuthSession = Depends(get_current_session),
                     db: Session = Depends(get_db)) -> User:
    return db.get(User, session.user_id)


def get_optional_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User | None:
    if authorization is None:
        return None
    session = get_current_session(authorization, db)
    return db.get(User, session.user_id)


def require_roles(*roles: RoleName):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if not has_role(user, *roles):
            raise HTTPException(status_code=403, detail=f"需要以下角色之一：{'、'.join(roles)}")
        return user
    return dependency


def serialize_user(user: User) -> dict:
    return {"id": user.id, "username": user.username, "display_name": user.display_name, "roles": sorted(resolve_roles(user.roles)), "active": user.active}
