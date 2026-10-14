import unittest

from fastapi.testclient import TestClient
from main import app


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_firebase_origins(self):
        for domain in ("web.app", "firebaseapp.com"):
            origin = f"https://project-ae205225-2ad4-4410-9fd.{domain}"
            response = self.client.get("/health", headers={"Origin": origin})
            self.assertEqual(response.headers["access-control-allow-origin"], origin)

    def test_unrelated_origin_is_not_allowed(self):
        response = self.client.get("/health", headers={"Origin": "https://example.com"})
        self.assertNotIn("access-control-allow-origin", response.headers)


if __name__ == "__main__":
    unittest.main()
