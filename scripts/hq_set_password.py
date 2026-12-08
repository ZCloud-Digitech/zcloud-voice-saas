"""Set (or reset) the password of an HQ Super Admin / partner admin, without echoing it.

    DATABASE_URL=... REDIS_URL=... OSS_JWT_SECRET=... venv/bin/python scripts/hq_set_password.py admin@example.com

The account is created as a Super Admin first when its e-mail is listed in
HQ_SUPER_ADMIN_EMAILS. Google sign-in needs no password.
"""

import asyncio
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(email: str) -> None:
    from api.hq.service import HqError, ensure_super_admins, set_user_password

    await ensure_super_admins()
    first = getpass.getpass("New password (min 10 chars): ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords do not match")
    try:
        await set_user_password(email, first)
    except HqError as exc:
        raise SystemExit(exc.message)
    print(f"Password updated for {email}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: hq_set_password.py <email>")
    asyncio.run(main(sys.argv[1].strip().lower()))
