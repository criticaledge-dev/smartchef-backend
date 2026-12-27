from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase


class HealthTests(TestCase):
    def test_postgres_available(self):
        with self.assertNumQueries(1) as queries:
            response = self.client.get("/health/")
        self.assertEqual(queries[0]["sql"], "SELECT 1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_postgres_unavailable(self):
        with patch("core.views.connection.cursor", side_effect=OperationalError("private")):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "error"})
