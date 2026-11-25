import argparse
import getpass
import os
from pathlib import Path

from sqlalchemy import select

from beta.auth import password_hash
from beta.db import Base, Record, factory, put, initialize


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "create-user"])
    parser.add_argument("--username")
    parser.add_argument("--role", choices=["admin", "reviewer", "annotator"], default="annotator")
    args = parser.parse_args()
    if not os.environ.get("DATABASE_URL"):
        Path("data").mkdir(exist_ok=True)
    engine, sessions = factory()
    if args.command == "init":
        initialize(engine)
        return
    if not args.username:
        parser.error("--username required")
    with sessions() as db:
        if db.scalar(select(Record).where(Record.kind == "user", Record.owner == args.username)):
            parser.error("User already exists")
        put(db, "user", {"password": password_hash(getpass.getpass("Password: ")), "role": args.role}, owner=args.username)
        db.commit()


if __name__ == "__main__":
    main()
