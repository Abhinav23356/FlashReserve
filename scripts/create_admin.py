"""Create an admin account or promote an existing account after password verification."""

import os

from sqlalchemy import func, select

from app.core.security import hash_password, verify_password
from app.db.session import SessionLocal
from app.models import User, UserRole


def main() -> None:
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    full_name = os.environ.get("ADMIN_FULL_NAME", "").strip()
    if not email or len(password) < 12 or not full_name:
        raise SystemExit("Set ADMIN_EMAIL, ADMIN_PASSWORD (at least 12 characters), and ADMIN_FULL_NAME")

    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            db.add(
                User(
                    email=email,
                    password_hash=hash_password(password),
                    full_name=full_name,
                    role=UserRole.ADMIN,
                )
            )
            print(f"Created admin account for {email}.")
            return
        if not verify_password(password, user.password_hash):
            raise SystemExit("That email already exists; ADMIN_PASSWORD must match the account password to promote it")
        user.role = UserRole.ADMIN
        print(f"Granted admin access to {email}.")


if __name__ == "__main__":
    main()
