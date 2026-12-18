import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openai import APITimeoutError, AuthenticationError, RateLimitError
from pymongo.errors import PyMongoError

from server import db
from server.auth import UserPublic, get_current_user
from server.llm import LLMServiceError
from server.main import app, mount_frontend_dist
from server.rate_limit import reset_rate_limiters
from server.routes import get_sessions_collection


class MainAppTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_rate_limiters()

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        reset_rate_limiters()

    @classmethod
    def tearDownClass(cls) -> None:
        db.client.close()

    def test_health_reports_ok_and_degraded_states_and_cors_headers(self) -> None:
        with (
            patch.object(db, "ensure_indexes", return_value=True) as ensure_idx,
            patch.object(db, "ping_database", return_value=(True, None)),
            patch.dict(
                os.environ,
                {"GROQ_API_KEY": "gsk-test", "OPENAI_API_KEY": ""},
                clear=False,
            ),
            TestClient(app) as client,
        ):
            ensure_idx.assert_called_once()
            health = client.get("/health", headers={"X-Request-ID": "req-123"})
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.headers.get("x-request-id"), "req-123")
            self.assertEqual(health.headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(health.headers.get("x-frame-options"), "DENY")
            self.assertEqual(
                health.headers.get("referrer-policy"),
                "strict-origin-when-cross-origin",
            )

            invalid_req_id = client.get(
                "/health",
                headers={"X-Request-ID": "bad id with spaces!"},
            )
            self.assertEqual(invalid_req_id.status_code, 200)
            self.assertNotEqual(
                invalid_req_id.headers.get("x-request-id"),
                "bad id with spaces!",
            )
            self.assertEqual(
                health.json(),
                {
                    "status": "ok",
                    "checks": {"database": "ok", "llm": "configured"},
                },
            )

            allowed_preflight = client.options(
                "/api/sessions",
                headers={
                    "Origin": "http://localhost:4173",
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(allowed_preflight.status_code, 200)
            self.assertEqual(
                allowed_preflight.headers.get("access-control-allow-origin"),
                "http://localhost:4173",
            )
            self.assertEqual(
                allowed_preflight.headers.get("access-control-allow-credentials"),
                "true",
            )

            allowed_get = client.get(
                "/api/rubrics",
                headers={"Origin": "http://localhost:5173"},
            )
            self.assertEqual(allowed_get.status_code, 200)
            self.assertEqual(
                allowed_get.headers.get("access-control-allow-origin"),
                "http://localhost:5173",
            )
            expose = allowed_get.headers.get("access-control-expose-headers", "")
            self.assertIn("X-Total-Count", expose)
            self.assertIn("Retry-After", expose)
            self.assertIn("X-Request-ID", expose)

            blocked_preflight = client.options(
                "/api/sessions",
                headers={
                    "Origin": "https://evil.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertIsNone(
                blocked_preflight.headers.get("access-control-allow-origin")
            )

        with (
            patch.object(db, "ensure_indexes", return_value=False),
            patch.object(db, "ping_database", return_value=(False, "unavailable")),
            patch.dict(
                os.environ,
                {"GROQ_API_KEY": "", "OPENAI_API_KEY": ""},
                clear=False,
            ),
            TestClient(app) as client,
        ):
            degraded = client.get("/health")
            self.assertEqual(degraded.status_code, 503)
            self.assertTrue(degraded.headers.get("x-request-id"))
            self.assertEqual(
                degraded.json(),
                {
                    "status": "degraded",
                    "checks": {"database": "unavailable", "llm": "unconfigured"},
                },
            )

    def test_handles_pymongo_and_specific_openai_errors_with_request_id(self) -> None:
        from datetime import datetime, timezone
        from uuid import uuid4

        fake_user = UserPublic(
            id=uuid4(),
            name="Test User",
            email="test@example.com",
            created_at=datetime.now(timezone.utc),
        )
        broken_collection = MagicMock()
        broken_collection.count_documents.side_effect = PyMongoError("Connection lost")
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_sessions_collection] = lambda: broken_collection

        with TestClient(app) as client:
            db_err_resp = client.get("/api/sessions", headers={"X-Request-ID": "db-err-1"})
            self.assertEqual(db_err_resp.status_code, 503)
            self.assertEqual(db_err_resp.headers.get("x-request-id"), "db-err-1")
            self.assertEqual(db_err_resp.json()["request_id"], "db-err-1")
            self.assertIn("database", db_err_resp.json()["detail"].lower())

            dummy_request = MagicMock()
            dummy_resp = MagicMock(status_code=429, headers={}, request=dummy_request)
            rate_err = LLMServiceError("rate limited")
            rate_err.__cause__ = RateLimitError("Too many requests", response=dummy_resp, body=None)

            timeout_err = LLMServiceError("timed out")
            timeout_err.__cause__ = APITimeoutError(request=dummy_request)

            auth_resp = MagicMock(status_code=401, headers={}, request=dummy_request)
            auth_err = LLMServiceError("invalid key")
            auth_err.__cause__ = AuthenticationError("Invalid key", response=auth_resp, body=None)

            for exc, expected_status in (
                (rate_err, 429),
                (timeout_err, 504),
                (auth_err, 503),
            ):
                with patch("server.routes.ask_question", side_effect=exc):
                    resp = client.post(
                        "/api/sessions",
                        json={"role": "backend intern"},
                        headers={"X-Request-ID": f"llm-{expected_status}"},
                    )
                self.assertEqual(resp.status_code, expected_status)
                self.assertEqual(resp.headers.get("x-request-id"), f"llm-{expected_status}")

    def test_ensure_indexes_creates_users_and_sessions_indexes(self) -> None:
        fake_users = MagicMock()
        fake_sessions = MagicMock()
        fake_db = {"users": fake_users, "sessions": fake_sessions}
        with patch.object(db, "get_db", return_value=fake_db):
            self.assertTrue(db.ensure_indexes())

        fake_users.create_index.assert_called_once_with("email", unique=True)
        fake_sessions.create_index.assert_called_once_with(
            [("user_id", 1), ("created_at", -1)]
        )

    def test_serves_built_spa_assets_protects_traversal_and_keeps_api_404(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            secret_file = root / "secret.txt"
            secret_file.write_text("TOP_SECRET", encoding="utf-8")

            dist_dir = root / "dist"
            assets_dir = dist_dir / "assets"
            assets_dir.mkdir(parents=True)
            (dist_dir / "index.html").write_text("<html><body>SPA</body></html>", encoding="utf-8")
            (dist_dir / "favicon.svg").write_text("<svg/>", encoding="utf-8")
            (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")

            test_app = FastAPI()

            @test_app.get("/api/ping")
            async def ping() -> dict[str, str]:
                return {"ping": "pong"}

            self.assertTrue(mount_frontend_dist(test_app, dist_dir))

            with TestClient(test_app) as client:
                self.assertEqual(client.get("/api/ping").json(), {"ping": "pong"})
                missing_api = client.get("/api/missing")
                self.assertEqual(missing_api.status_code, 404)
                self.assertEqual(missing_api.json(), {"detail": "Not found"})

                root_resp = client.get("/")
                self.assertEqual(root_resp.status_code, 200)
                self.assertIn("SPA", root_resp.text)

                spa_route = client.get("/history/123")
                self.assertEqual(spa_route.status_code, 200)
                self.assertIn("SPA", spa_route.text)

                asset_resp = client.get("/assets/app.js")
                self.assertEqual(asset_resp.status_code, 200)
                self.assertIn("console.log('ok')", asset_resp.text)

                favicon_resp = client.get("/favicon.svg")
                self.assertEqual(favicon_resp.status_code, 200)
                self.assertIn("<svg/>", favicon_resp.text)

                traversal = client.get("/../secret.txt")
                self.assertNotIn("TOP_SECRET", traversal.text)


if __name__ == "__main__":
    unittest.main()
