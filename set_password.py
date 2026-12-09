"""Give an account a new password.

Usage:
    python set_password.py admin@example.com             asks for the new password (hidden input)
    python set_password.py admin@example.com --random    generates one and saves it in
                                                         instance/<e-mail>-wachtwoord.txt

The password is only stored hashed in the database. Use this before making the
site reachable from the internet: the seed passwords are public in the README.
"""
import getpass
import secrets
import sys
from pathlib import Path

from sqlalchemy import select

from app import create_app
from app.extensions import db
from app.models import User

MIN_LENGTH = 8


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 1
    email = args[0].strip().lower()

    app = create_app()
    with app.app_context():
        user = db.session.scalar(select(User).where(User.email == email))
        if user is None:
            print(f"Geen account gevonden voor {email}.")
            return 1

        if "--random" in argv:
            password = secrets.token_urlsafe(12)
            target = Path(app.instance_path) / f"{email.split('@')[0]}-wachtwoord.txt"
            target.write_text(f"{email}\n{password}\n", encoding="utf-8")
            message = f"Nieuw wachtwoord voor {email} opgeslagen in {target}"
        else:
            password = getpass.getpass("Nieuw wachtwoord: ")
            if len(password) < MIN_LENGTH:
                print(f"Het wachtwoord moet minimaal {MIN_LENGTH} tekens lang zijn.")
                return 1
            if password != getpass.getpass("Herhaal wachtwoord: "):
                print("De wachtwoorden komen niet overeen.")
                return 1
            message = f"Wachtwoord van {email} is gewijzigd."

        user.set_password(password)
        db.session.commit()
        print(message)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
