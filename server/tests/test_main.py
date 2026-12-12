import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server import db
from server.main import app, mount_frontend_dist


class MainAppTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        db.client.close()

    def test_health_and_cors_headers_for_allowed_and_disallowed_origins(self) -> None:
        with TestClient(app) as client:
            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json(), {"status": "ok"})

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
