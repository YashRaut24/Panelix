import copy
import os
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from server import auth, db
from server.rate_limit import reset_rate_limiters
from server.auth import (
    AUTH_COOKIE_NAME,
    create_access_token,
    decode_access_token,
    get_users_collection,
    hash_password,
    verify_password,
)
from server.main import app


class FakeUsersCollection:
    def __init__(self) -> None:
        self.documents: dict[str, dict[str, object]] = {}

    def insert_one(self, document: dict[str, object]) -> None:
        self.documents[str(document["_id"])] = copy.deepcopy(document)

    def find_one(self, query: dict[str, object]) -> dict[str, object] | None:
        for document in self.documents.values():
            if all(document.get(key) == value for key, value in query.items()):
                return copy.deepcopy(document)
        return None


class AuthUnitTests(unittest.TestCase):
    def test_password_hashing_and_verification(self) -> None:
        encoded = hash_password("correct-horse-battery")
        self.assertTrue(encoded.startswith("scrypt$"))
        self.assertTrue(verify_password("correct-horse-battery", encoded))
        self.assertFalse(verify_password("wrong-password", encoded))
        self.assertFalse(verify_password("anything", "malformed-hash"))

    def test_create_and_decode_access_token(self) -> None:
        user_id = uuid4()
        with patch.dict(os.environ, {"AUTH_SECRET": "test-secret-key"}, clear=False):
            token = create_access_token(user_id, "user@example.com", ttl_seconds=120)
            payload = decode_access_token(token)
            self.assertEqual(payload["sub"], str(user_id))
            self.assertEqual(payload["email"], "user@example.com")

            header_b64, payload_b64, sig_b64 = token.split(".")
            flipped = "A" if sig_b64[0] != "A" else "B"
            tampered = f"{header_b64}.{payload_b64}.{flipped}{sig_b64[1:]}"
            with self.assertRaises(ValueError):
                decode_access_token(tampered)

            expired = create_access_token(user_id, "user@example.com", ttl_seconds=-5)
            with self.assertRaisesRegex(ValueError, "expired"):
                decode_access_token(expired)

            with patch.dict(os.environ, {"AUTH_SECRET": "other-secret"}, clear=False):
                with self.assertRaisesRegex(ValueError, "signature"):
                    decode_access_token(token)

    def test_validate_auth_configuration_in_production(self) -> None:
        with patch.dict(
            os.environ,
            {"APP_ENV": "production", "AUTH_SECRET": "", "JWT_SECRET": ""},
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "AUTH_SECRET"):
                auth.validate_auth_configuration()

        with patch.dict(
            os.environ,
            {
                "APP_ENV": "production",
                "AUTH_SECRET": "change-me-to-a-long-random-secret",
                "JWT_SECRET": "",
            },
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "AUTH_SECRET"):
                auth.validate_auth_configuration()

        with patch.dict(
            os.environ,
            {"APP_ENV": "production", "AUTH_SECRET": "super-strong-prod-secret"},
            clear=False,
        ):
            auth.validate_auth_configuration()


class AuthRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_rate_limiters()
        self.users = FakeUsersCollection()
        app.dependency_overrides[get_users_collection] = lambda: self.users
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        reset_rate_limiters()

    @classmethod
    def tearDownClass(cls) -> None:
        db.client.close()

    def test_register_login_me_and_logout_flow(self) -> None:
        with patch.dict(os.environ, {"AUTH_SECRET": "route-test-secret"}, clear=False):
            register_response = self.client.post(
                "/api/auth/register",
                json={
                    "name": "Alex Rivera",
                    "email": "Alex@Example.com",
                    "password": "password123",
                },
            )
            self.assertEqual(register_response.status_code, 201, register_response.text)
            data = register_response.json()
            self.assertEqual(data["user"]["email"], "alex@example.com")
            self.assertEqual(data["user"]["name"], "Alex Rivera")
            self.assertTrue(data["access_token"])
            self.assertIn(AUTH_COOKIE_NAME, register_response.cookies)

            duplicate = self.client.post(
                "/api/auth/register",
                json={
                    "name": "Alex Two",
                    "email": "alex@example.com",
                    "password": "password123",
                },
            )
            self.assertEqual(duplicate.status_code, 409)

            me_via_cookie = self.client.get("/api/auth/me")
            self.assertEqual(me_via_cookie.status_code, 200, me_via_cookie.text)
            self.assertEqual(me_via_cookie.json()["email"], "alex@example.com")

            logout_response = self.client.post("/api/auth/logout")
            self.assertEqual(logout_response.status_code, 200)

            after_logout = self.client.get("/api/auth/me")
            self.assertEqual(after_logout.status_code, 401)

            bad_login = self.client.post(
                "/api/auth/login",
                json={"email": "alex@example.com", "password": "wrong-password"},
            )
            self.assertEqual(bad_login.status_code, 401)

            login_response = self.client.post(
                "/api/auth/login",
                json={"email": "alex@example.com", "password": "password123"},
            )
            self.assertEqual(login_response.status_code, 200, login_response.text)
            token = login_response.json()["access_token"]

            with TestClient(app) as bearer_client:
                me_via_bearer = bearer_client.get(
                    "/api/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(me_via_bearer.status_code, 200)
                self.assertEqual(me_via_bearer.json()["id"], data["user"]["id"])

    def test_auth_endpoints_enforce_rate_limit(self) -> None:
        with patch.dict(
            os.environ,
            {"AUTH_RATE_LIMIT_MAX_REQUESTS": "2", "AUTH_RATE_LIMIT_WINDOW_SECONDS": "60"},
            clear=False,
        ):
            first = self.client.post(
                "/api/auth/login",
                json={"email": "nobody@example.com", "password": "password123"},
            )
            second = self.client.post(
                "/api/auth/login",
                json={"email": "nobody@example.com", "password": "password123"},
            )
            third = self.client.post(
                "/api/auth/login",
                json={"email": "nobody@example.com", "password": "password123"},
            )
        self.assertEqual(first.status_code, 401)
        self.assertEqual(second.status_code, 401)
        self.assertEqual(third.status_code, 429)
        self.assertIn("retry-after", third.headers)

    def test_logout_clears_cookie_with_matching_cross_site_attributes(self) -> None:
        with patch.dict(
            os.environ,
            {"AUTH_COOKIE_SAMESITE": "none", "AUTH_COOKIE_SECURE": "true"},
            clear=False,
        ):
            logout_response = self.client.post("/api/auth/logout")
        self.assertEqual(logout_response.status_code, 200)
        set_cookie = logout_response.headers.get("set-cookie", "")
        self.assertIn(f"{AUTH_COOKIE_NAME}=", set_cookie)
        self.assertIn("SameSite=none", set_cookie)
        self.assertIn("Secure", set_cookie)


if __name__ == "__main__":
    unittest.main()
