"""Create an initial admin for a non-seeded database. Run from backend after installing dependencies."""
import argparse
import getpass
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND = PROJECT_ROOT / "backend"
if not BACKEND.is_dir():  # In the Docker image, /app/app is the importable backend package.
    BACKEND = PROJECT_ROOT
sys.path.insert(0, str(BACKEND))

from app.database import Base, engine, ensure_schema_compatibility, SessionLocal
from app.models import User
from app.security import DEMO_SUPER_ADMIN_USERNAME, hash_password


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--super-admin", action="store_true", help="Create a super administrator who manages admin grants.")
    args = parser.parse_args()
    username = os.getenv("INITIAL_ADMIN_USERNAME") or input("Admin username: ").strip()
    if username == DEMO_SUPER_ADMIN_USERNAME:
        raise SystemExit("This username is reserved for local demo data.")
    default_display = "超级管理员" if args.super_admin else "系统管理员"
    display = os.getenv("INITIAL_ADMIN_NAME") or input("Display name: ").strip() or default_display
    password = os.getenv("INITIAL_ADMIN_PASSWORD") or getpass.getpass("Strong password (minimum 14 characters): ")
    if len(password) < 14:
        raise SystemExit("Refusing to create admin: use at least 14 characters for the initial password.")
    Base.metadata.create_all(bind=engine)
    ensure_schema_compatibility()
    with SessionLocal() as db:
        if db.query(User).filter(User.username == username).first():
            raise SystemExit("A user with that username already exists.")
        roles = ["reader", "reviewer", "super_admin" if args.super_admin else "admin"]
        user = User(username=username, display_name=display, password_hash=hash_password(password),
                    roles=roles, active=True)
        db.add(user)
        db.commit()
        print(f"Created administrator {username!r} with roles {'/'.join(roles)}.")
        print("Store the credentials securely; the password is not printed.")

if __name__ == "__main__":
    main()
