"""Create a staff account or recover a password from the trusted backend host."""
import argparse
from getpass import getpass

from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy import select

from .auth import NewUser, PERMISSIONS, create_user, hash_password, revoke_access, users
from .db import engine, metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create")
    create.add_argument("username")
    create.add_argument("--role", choices=PERMISSIONS, default="agent")
    actions.add_parser("reset").add_argument("username")
    args = parser.parse_args()
    password = getpass("New password (15–128 characters): ")
    if password != getpass("Repeat password: "):
        raise SystemExit("Passwords did not match.")
    metadata.create_all(engine)
    if args.action == "create":
        account = create_user(NewUser(username=args.username, password=password, role=args.role))
        print(f"Created {account['username']} ({account['role']}).")
    else:
        with engine.begin() as conn:
            match = users.c.username == args.username.lower()
            result = conn.execute(users.update().where(match).values(password_hash=hash_password(SecretStr(password))))
            if not result.rowcount:
                raise SystemExit("Unknown account.")
            target = conn.scalar(select(users.c.id).where(match))
            revoke_access(conn, target, temporary=False)
        print("Password reset. Existing sessions revoked.")


if __name__ == "__main__":
    try:
        main()
    except ValidationError:
        raise SystemExit("Use 3–48 username characters (letters, numbers, ._-), starting with a letter or number, "
                         "and a 15–128 character password.") from None
    except HTTPException as exc:
        raise SystemExit(exc.detail) from None
