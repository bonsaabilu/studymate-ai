"""Promote (or demote) an existing StudyMate AI account to administrator.

This is the secure way to create the first admin: it runs on the machine that
hosts the database, so the role can never be granted through the web API or
from the browser.

Usage::

    python -m app.promote_admin you@example.com          # grant admin
    python -m app.promote_admin --demote you@example.com # remove admin
    python -m app.promote_admin --list                   # show all admins

After promoting an account, sign out and sign back in so the browser picks up
the new role, then open the "Admin" entry in the sidebar.
"""

from __future__ import annotations

import argparse
import sys

from app.database import SessionLocal, User, init_db
from app.services.auth import ROLE_ADMIN, ROLE_USER


def _find(db, email: str) -> User | None:
    return db.query(User).filter(User.email == (email or "").strip().lower()).first()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.promote_admin",
        description="Grant or remove the StudyMate AI administrator role.",
    )
    parser.add_argument("email", nargs="?", help="Email of an existing account.")
    parser.add_argument("--demote", action="store_true", help="Remove the admin role instead.")
    parser.add_argument("--list", action="store_true", help="List all administrators and exit.")
    args = parser.parse_args(argv)

    init_db()  # make sure the newest columns/tables exist
    db = SessionLocal()
    try:
        if args.list:
            admins = db.query(User).filter(User.role == ROLE_ADMIN).all()
            if not admins:
                print("No administrators yet.")
            for user in admins:
                print(f"  {user.email}  ({user.full_name})")
            return 0

        if not args.email:
            parser.error("an email address is required (or use --list)")

        user = _find(db, args.email)
        if user is None:
            print(f"No account found for {args.email!r}. Register it in the app first.")
            return 1

        user.role = ROLE_USER if args.demote else ROLE_ADMIN
        if not args.demote:
            user.is_active = True
        db.commit()

        action = "removed admin from" if args.demote else "promoted"
        print(f"Successfully {action} {user.email}.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
