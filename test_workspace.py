"""Run on a disposable database after migrations. Only identity lookup is stubbed."""

import os
import unittest
from uuid import uuid4

import httpx
from sqlalchemy import text

from app.config import AUTH_ORIGIN
from app.database import SessionLocal, engine
from app.identity import Identity, current_user
from app.main import app


@unittest.skipUnless(
    os.getenv("DISPOSABLE_WORKSPACE_TEST") == "1", "Requires disposable PostgreSQL"
)
class WorkspaceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.addAsyncCleanup(engine.dispose)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test/api/v1/",
            headers={"Origin": AUTH_ORIGIN},
        )
        self.addAsyncCleanup(self.client.aclose)
        self.people = []
        async with SessionLocal.begin() as db:
            for name in ("Owner", "Second", "Member", "Other", "New"):
                uid = str(uuid4())
                person = Identity(id=uid, name=name, email=uid + "@example.com")
                self.people.append(person)
                await db.execute(
                    text(
                        'INSERT INTO auth."user"(id,name,email) VALUES (:id,:name,:email)'
                    ),
                    person.model_dump(),
                )
            self.ids = [str(uuid4()), str(uuid4())]
            for oid, owner in zip(self.ids, self.people, strict=False):
                args = {"oid": oid, "uid": owner.id}
                for sql in [
                    "INSERT INTO core.organization(id,name,slug) VALUES (:oid,:oid,:oid)",
                    "INSERT INTO core.organization_profile(organization_id,country_code,timezone,created_by,status) VALUES (:oid,'IN','UTC',:uid,'active')",
                    "INSERT INTO core.organization_settings(organization_id) VALUES (:oid)",
                    "INSERT INTO core.organization_limits VALUES (:oid,3,1)",
                    """INSERT INTO core.member(id,"organizationId","userId",role) VALUES (:uid,:oid,:uid,'owner')""",
                ]:
                    await db.execute(text(sql), args)
        self.actor = self.people[0]
        app.dependency_overrides[current_user] = lambda: self.actor
        self.addCleanup(app.dependency_overrides.pop, current_user)

    async def test_workspace_roles(self):
        client = self.client
        a, b = ["workspaces/" + oid for oid in self.ids]
        owner, second, member, other, new = self.people
        self.assertEqual((await client.get(b)).status_code, 403)
        self.assertEqual((await client.get(a)).raise_for_status().json()["members"], 1)
        settings = {"name": "Acme", "timezone": "Asia/Kolkata", "follow_up_days": 5}
        self.assertEqual(
            (await client.patch(b + "/settings", json=settings)).status_code, 403
        )
        (await client.patch(a + "/settings", json=settings)).raise_for_status()
        self.assertEqual((await client.get(a)).json()["follow_up_days"], 5)
        prefs = {
            "timezone": "Asia/Kolkata",
            "digest_enabled": True,
            "digest_time": "09:30",
        }
        (await client.patch(a + "/preferences", json=prefs)).raise_for_status()
        self.assertEqual((await client.get(a)).json()["digest_time"], "09:30")

        def data(user):
            return {"email": user.email, "name": user.name}

        invited = await client.post(a + "/invitations", json=data(member))
        token = {"token": invited.raise_for_status().json()["token"]}
        self.assertEqual(
            (await client.post(a + "/invitations", json=data(member))).status_code, 409
        )
        self.assertEqual(
            (await client.post("invitations/accept", json=token)).status_code, 403
        )
        self.actor = member
        (await client.post("invitations/accept", json=token)).raise_for_status()
        self.assertEqual(
            (await client.post("invitations/accept", json=token)).status_code, 410
        )
        self.assertFalse((await client.get(a)).json()["configured"])
        self.assertEqual(
            (await client.patch(a + "/settings", json=settings)).status_code, 403
        )
        self.assertEqual(
            (await client.post(a + "/invitations", json=data(other))).status_code, 403
        )
        self.assertEqual((await client.get("admin/dashboard")).status_code, 403)
        self.actor = owner
        team = (await client.get(a + "/team")).json()["people"]
        mid = next(m["id"] for m in team if not m["self"])
        (
            await client.patch(a + "/team/" + mid, json={"role": "admin"})
        ).raise_for_status()
        self.actor = member
        self.assertEqual(
            (
                await client.post(a + "/team/" + owner.id + "/remove", json={})
            ).status_code,
            404,
        )
        self.assertEqual(
            (
                await client.post(
                    a + "/invitations", json={**data(other), "role": "admin"}
                )
            ).status_code,
            403,
        )
        (await client.post(a + "/invitations", json=data(other))).raise_for_status()
        self.assertEqual(
            (await client.post(a + "/invitations", json=data(new))).status_code, 409
        )
        iid = (await client.get(a + "/team")).json()["pending"][0]["id"]
        (
            await client.post(a + "/invitations/" + iid + "/revoke", json={})
        ).raise_for_status()
        token = (await client.post(a + "/invitations", json=data(second))).json()[
            "token"
        ]
        self.actor = second
        (
            await client.post("invitations/accept", json={"token": token})
        ).raise_for_status()
        self.assertEqual(len((await client.get("me")).json()["workspaces"]), 2)
        self.assertEqual((await client.get(b)).json()["members"], 1)
        self.assertEqual(
            (await client.post(b + "/team/" + mid + "/remove", json={})).status_code,
            404,
        )
        self.actor = owner
        (await client.post(a + "/team/" + mid + "/remove", json={})).raise_for_status()
        self.actor = member
        self.assertEqual((await client.get(a)).status_code, 403)
        async with SessionLocal.begin() as db:
            await db.execute(
                text(
                    "UPDATE core.organization_profile SET status='suspended' WHERE organization_id=:id"
                ),
                {"id": self.ids[0]},
            )
        self.actor = owner
        self.assertTrue((await client.get("me")).json()["restricted"])
        self.assertEqual((await client.get(a)).status_code, 403)

    async def test_transfer(self):
        owner, other = self.people[:2]
        base = "workspaces/" + self.ids[0] + "/team/"
        async with SessionLocal.begin() as db:
            await db.execute(
                text("""INSERT INTO core.member(id,"organizationId","userId",role)
                VALUES (:id,:oid,:user,'member')"""),
                {"id": "m" + other.id, "oid": self.ids[0], "user": other.id},
            )
        url = base + "m" + other.id + "/transfer"
        self.assertEqual(
            (await self.client.post(url, json={"email": owner.email})).status_code, 409
        )
        (await self.client.post(url, json={"email": other.email})).raise_for_status()
        self.assertEqual(
            (await self.client.post(url, json={"email": other.email})).status_code, 403
        )
        self.actor = other
        people = (await self.client.get(base.rstrip("/"))).json()["people"]
        self.assertEqual(
            {p["email"]: p["role"] for p in people},
            {owner.email: "admin", other.email: "owner"},
        )

    async def test_rls(self):
        async with SessionLocal.begin() as db:
            await db.execute(text("SET LOCAL ROLE clariask_tenant"))
            self.assertEqual(
                await db.scalar(text("SELECT count(*) FROM core.member")), 0
            )
            await db.execute(
                text("SELECT set_config('app.workspace',:id,true)"), {"id": self.ids[0]}
            )
            self.assertEqual(
                await db.scalar(text("SELECT count(*) FROM core.member")), 1
            )
            self.assertEqual(
                await db.scalar(text("SELECT count(*) FROM core.directory")), 1
            )
            result = await db.execute(
                text("UPDATE core.organization SET name='Denied' WHERE id=:id"),
                {"id": self.ids[1]},
            )
            self.assertEqual(result.rowcount, 0)
        async with SessionLocal.begin() as db:
            self.assertTrue(
                await db.scalar(
                    text(
                        "SELECT current_user <> 'clariask_tenant' AND coalesce(current_setting('app.workspace',true),'')=''"
                    )
                )
            )
