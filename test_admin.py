"""Only run with a disposable stack and an explicitly designated test admin."""

import os
import secrets
import unittest

import httpx


@unittest.skipUnless(
    os.getenv("DISPOSABLE_ADMIN_TEST") == "1", "Needs an isolated test database"
)
class AdminTest(unittest.TestCase):
    def test_tenant_lifecycle(self):
        origin = os.environ["BETTER_AUTH_URL"]

        def client():
            return httpx.Client(
                base_url=origin, headers={"Origin": origin}, trust_env=False, timeout=20
            )

        admin = client()
        owner = client()
        self.addCleanup(admin.close)
        self.addCleanup(owner.close)
        base = "/api/platform/admin/"
        tenants = base + "tenants"
        invites = "/api/platform/invitations/"
        login = "/api/auth/sign-in/email"
        self.assertEqual(owner.get(tenants).status_code, 401)
        admin.post(
            login,
            json={
                "email": os.environ["TEST_EMAIL"],
                "password": os.environ["TEST_PASSWORD"],
            },
        ).raise_for_status()
        stats = admin.get(base + "dashboard").raise_for_status().json()
        slug = "sample-" + secrets.token_hex(6)
        email = slug + "@example.com"
        profile = {
            "name": "Northstar Industries",
            "country_code": "IN",
            "timezone": "Asia/Kolkata",
            "max_users": 8,
            "max_mailboxes": 3,
        }
        data = dict(**profile, slug=slug, email=email, owner="Sam Rivera")
        self.assertEqual(
            admin.post(
                tenants, json=data, headers={"Origin": "https://example.com"}
            ).status_code,
            403,
        )
        created = admin.post(tenants, json=data).raise_for_status().json()
        item = tenants + "/" + created["id"]
        self.assertEqual(admin.post(tenants, json=data).status_code, 409)
        self.assertEqual(
            admin.get(base + "dashboard").json()["total"], stats["total"] + 1
        )
        admin.patch(item, json={**profile, "max_users": 20}).raise_for_status()
        self.assertEqual(admin.get(item).json()["max_users"], 20)
        token = (
            admin.post(item + "/reissue", json={}).raise_for_status().json()["token"]
        )
        self.assertEqual(
            owner.post(
                invites + "preview", json={"token": created["token"]}
            ).status_code,
            410,
        )
        self.assertEqual(
            admin.post(invites + "accept", json={"token": token}).status_code, 403
        )
        password = secrets.token_urlsafe(20)
        owner.post(
            invites + "register", json={"token": token, "password": password}
        ).raise_for_status()
        owner.post(
            login, json={"email": email, "password": password}
        ).raise_for_status()
        owner.post(invites + "accept", json={"token": token}).raise_for_status()
        self.assertEqual(
            owner.post(invites + "accept", json={"token": token}).status_code, 410
        )
        self.assertEqual(owner.get("/api/me").json()["workspaces"][0]["role"], "owner")
        for route in (
            tenants,
            item,
            base + "users",
            base + "invitations",
            base + "audit-events",
            base + "dashboard",
        ):
            self.assertEqual(owner.get(route).status_code, 403)
        self.assertEqual(owner.post(item + "/suspend", json={}).status_code, 403)
        for action, count in (("suspend", 0), ("activate", 1), ("archive", 0)):
            admin.post(item + "/" + action, json={}).raise_for_status()
            self.assertEqual(len(owner.get("/api/me").json()["workspaces"]), count)
        self.assertEqual(admin.post(item + "/activate", json={}).status_code, 409)
        history = admin.get(
            base + "audit-events", params={"tenant_id": created["id"]}
        ).json()
        self.assertIn("invitation.accepted", [e["action"] for e in history])
        self.assertNotIn(token, str(history))
