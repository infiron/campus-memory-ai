from datetime import timedelta
import hashlib
from secrets import token_urlsafe

from sqlalchemy import select

from ..models import User, utcnow


SETUP_LINK_LIFETIME = timedelta(hours=24)
DEMO_USERNAMES = {"reader_demo", "contributor_demo", "reviewer_demo", "admin_demo", "super_admin_demo"}


def setup_token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def issue_setup_token(user: User) -> str:
    token = token_urlsafe(32)
    user.setup_token_digest = setup_token_digest(token)
    user.setup_expires_at = utcnow() + SETUP_LINK_LIFETIME
    return token


def clear_setup_token(user: User) -> None:
    user.setup_token_digest = None
    user.setup_expires_at = None


def valid_password_link(token: str, *, initial_setup: bool):
    return select(User).where(
        User.setup_token_digest == setup_token_digest(token),
        User.password_setup_pending.is_(initial_setup),
        User.active.is_(True),
        User.setup_expires_at > utcnow(),
    )
