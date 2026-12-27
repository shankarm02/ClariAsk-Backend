"""Grant the first platform role to an explicitly provisioned Better Auth user."""

import argparse
import asyncio

from sqlalchemy import text

from app.database import SessionLocal


async def provision(email: str):
    async with SessionLocal.begin() as db:
        await db.execute(text("LOCK TABLE core.platform_admin IN EXCLUSIVE MODE"))
        if await db.scalar(text("SELECT EXISTS(SELECT FROM core.platform_admin)")):
            raise SystemExit("An administrator already exists. Bootstrap disabled.")
        user_id = await db.scalar(
            text('SELECT id FROM auth."user" WHERE email=:email'),
            {"email": email.lower()},
        )
        if not user_id:
            raise SystemExit("Provision the Better Auth account first.")
        await db.execute(
            text("INSERT INTO core.platform_admin(user_id) VALUES (:id)"),
            {"id": user_id},
        )
        await db.execute(
            text(
                "INSERT INTO audit.events(actor_id,action) VALUES (:id,'admin.provisioned')"
            ),
            {"id": user_id},
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    asyncio.run(provision(parser.parse_args().email))
