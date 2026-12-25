"""Integration test against a running local stack and a provisioned test account."""
import os
import unittest

import httpx


@unittest.skipUnless(os.getenv("TEST_PASSWORD"), "Set test account credentials")
class LoginTest(unittest.TestCase):
    def test_session_lifecycle(self):
        origin = os.environ.get("BETTER_AUTH_URL", "http://localhost:3000")
        email = os.environ["TEST_EMAIL"]
        with httpx.Client(base_url=origin, headers={"Origin": origin}, trust_env=False) as client:
            self.assertEqual(client.get("/api/me").status_code, 401)
            self.assertEqual(client.post("/api/auth/sign-up/email", json={}).status_code, 404)
            endpoint = "/api/auth/sign-in/email"
            bad = client.post(endpoint, json={"email": email, "password": "incorrect"})
            self.assertEqual(bad.status_code, 401)
            credentials = {"email": email, "password": os.environ["TEST_PASSWORD"]}
            login = client.post(endpoint, json=credentials)
            self.assertEqual(login.status_code, 200)
            self.assertIn("httponly", login.headers["set-cookie"].lower())
            session = client.get("/api/me")
            self.assertEqual(session.status_code, 200)
            self.assertEqual(session.json()["email"], email)
            old_cookie = session.request.headers["cookie"]
            self.assertEqual(client.post("/api/auth/sign-out", json={}).status_code, 200)
            replay = client.get("/api/me", headers={"cookie": old_cookie})
            self.assertEqual(replay.status_code, 401)
