"""Normalize or reverse ordinary-user roles in an explicitly selected SQLite database."""
import argparse
import json
from pathlib import Path
import sqlite3

from sqlalchemy import Text, cast, create_engine, select, text, update
from sqlalchemy.orm import Session

from .models import OperationLog, User
from .security import LEGACY_ROLES, STAFF_ROLES, compatibility_roles, resolve_roles


VERSION = "ordinary-roles-v1"
NORMALIZE = "user.roles.normalize"
REVERSE = "user.roles.reverse"


class RoleMigrationError(ValueError):
    pass


def _read_roles(db: Session) -> dict[int, list[str]]:
    roles = {}
    exceptional = []
    for user_id, raw in db.execute(select(User.id, cast(User.roles, Text)).order_by(User.id)):
        try:
            stored = json.loads(raw) if raw is not None else None
        except (ValueError, TypeError):
            stored = None
        if not resolve_roles(stored) or len(stored) != len(set(stored)):
            exceptional.append(user_id)
        else:
            roles[user_id] = stored
    if exceptional:
        raise RoleMigrationError(f"Exceptional role arrays for user IDs: {', '.join(map(str, exceptional))}")
    return roles


def _reversal_roles(current: list[str], previous: list[str]) -> list[str]:
    effective = resolve_roles(current)
    # Restore the old encoding only when it still represents the current grants.
    if (previous and set(previous) <= LEGACY_ROLES | STAFF_ROLES
            and effective == resolve_roles(previous)):
        return previous
    return compatibility_roles(effective, previous)


def migrate_roles(copy_path: Path, *, reverse: bool = False) -> int:
    """Return the number of changed users. This never uses the configured app database."""
    path = copy_path.resolve(strict=True)
    if not path.is_file():
        raise RoleMigrationError("Select an existing SQLite database.")
    engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(path.as_uri() + "?mode=rw", uri=True))
    try:
        with Session(engine) as db, db.begin():
            db.execute(text("PRAGMA foreign_keys = ON"))
            db.execute(text("BEGIN IMMEDIATE"))
            before = _read_roles(db)
            last = db.scalar(
                select(OperationLog).where(
                    OperationLog.target_type == "system_setting",
                    OperationLog.target_id == VERSION,
                    OperationLog.action.in_((NORMALIZE, REVERSE)),
                ).order_by(OperationLog.id.desc()).limit(1)
            )
            action = REVERSE if reverse else NORMALIZE
            if last and last.action == action:
                return 0
            if reverse and not last:
                raise RoleMigrationError("No completed role normalization to reverse.")

            previous = last.details["before"] if reverse else {}
            after = {
                user_id: (
                    _reversal_roles(stored, previous.get(str(user_id), []))
                    if reverse else sorted(resolve_roles(stored))
                )
                for user_id, stored in before.items()
            }
            changed = 0
            for user_id, stored in after.items():
                if stored != before[user_id]:
                    db.execute(update(User).where(User.id == user_id).values(roles=stored))
                    changed += 1
            if db.execute(text("PRAGMA foreign_key_check")).first():
                raise RoleMigrationError("Foreign key check failed. Role transaction rolled back.")
            db.add(OperationLog(
                action=action, target_type="system_setting", target_id=VERSION,
                details={
                    "actor_type": "system", "changed_count": changed,
                    "before": before, "after": after,
                },
            ))
        return changed
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("normalize", "reverse"))
    parser.add_argument("--sqlite-file", "--sqlite-copy", dest="sqlite_file", type=Path, required=True)
    args = parser.parse_args()
    try:
        changed = migrate_roles(args.sqlite_file, reverse=args.operation == "reverse")
    except (OSError, RoleMigrationError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{VERSION} {args.operation}: {changed} user role arrays changed")


if __name__ == "__main__":
    main()
