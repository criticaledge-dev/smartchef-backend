from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import UserProfile, WeightHistory

PROFILE = "/api/v1/profile/"
HISTORY = PROFILE + "weight-history/"


class ProfileTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("profile@example.com")
        cls.other = get_user_model().objects.create_user("other@example.com")

    def setUp(self):
        self.login_as(self.user)
        self.data = {
            "birth_date": "2000-06-15", "height_cm": "175.50", "current_weight_kg": "75.00",
            "sex": "unspecified", "activity_level": "moderate", "goal": "maintain",
        }

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def create(self, **changes):
        return self.client.post(PROFILE, self.data | changes, format="json")

    def update(self, **changes):
        return self.client.patch(PROFILE, changes, format="json")

    def test_create_defaults_and_get(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["meals_per_day"], 3)
        self.assertEqual(response.data["default_servings"], 1)
        self.assertIsNone(response.data["target_weight_kg"])
        self.assertIn("age", response.data)
        self.assertEqual(self.client.get(PROFILE).json(), response.json())

    def test_partial_update(self):
        self.create(target_weight_kg=70)
        result = self.update(default_servings=4, target_weight_kg=None)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["default_servings"], 4)
        self.assertIsNone(result.data["target_weight_kg"])
        for key, value in self.data.items():
            self.assertEqual(result.data[key], value)

    def test_missing(self):
        result = self.client.get(PROFILE)
        self.assertEqual(result.status_code, 404)
        self.assertIn("detail", result.data)
        self.assertEqual(self.update(goal="maintain").status_code, 404)
        self.assertEqual(self.client.get(HISTORY).json(), [])

    def test_duplicate(self):
        self.create()
        self.assertEqual(self.create(current_weight_kg=90).status_code, 400)
        self.assertEqual(WeightHistory.objects.count(), 1)

    def test_jwt_required(self):
        self.client.credentials()
        for response in (self.client.get(PROFILE), self.create(), self.update(goal="maintain"),
                         self.client.get(HISTORY)):
            self.assertEqual(response.status_code, 401)

    def test_isolation(self):
        self.create()
        self.login_as(self.other)
        self.assertEqual(self.client.get(PROFILE, {"user": self.user.pk}).status_code, 404)
        self.assertEqual(self.update(height_cm=180).status_code, 404)
        self.create(current_weight_kg=80)
        self.login_as(self.user)
        self.assertEqual(self.client.get(PROFILE).data["current_weight_kg"], "75.00")
        rows = self.client.get(HISTORY, {"user": self.other.pk}).json()
        self.assertEqual([row["weight_kg"] for row in rows], ["75.00"])

    def test_cannot_assign_user(self):
        for field in ("user", "user_id"):
            self.assertEqual(self.create(**{field: str(self.other.pk)}).status_code, 400)
        self.create()
        for field in ("user", "user_id"):
            self.assertEqual(self.update(**{field: str(self.other.pk)}).status_code, 400)
        self.assertEqual(UserProfile.objects.get().user, self.user)

    def test_birth_date(self):
        for invalid in ("2025-02-29", (timezone.localdate() + timedelta(days=1)).isoformat()):
            self.assertEqual(self.create(birth_date=invalid).status_code, 400)

    def test_age_changes_without_saving(self):
        self.create()
        for day, age in ((14, 24), (15, 25), (16, 25)):
            with patch("profiles.models.timezone.localdate", return_value=date(2025, 6, day)):
                self.assertEqual(self.client.get(PROFILE).data["age"], age)

    def test_invalid_inputs(self):
        self.create()
        for field, values in {
            "height_cm": [0, -1], "current_weight_kg": [0, -1], "target_weight_kg": [0, -1],
            "meals_per_day": [1, 7], "default_servings": [0, 21],
            "sex": ["other"], "goal": ["invalid"], "activity_level": ["unknown"],
        }.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    result = self.update(**{field: value})
                    self.assertEqual(result.status_code, 400)
                    self.assertIn(field, result.data)
        self.assertEqual(WeightHistory.objects.count(), 1)

    def test_inclusive_limits(self):
        for meals, servings in ((2, 1), (6, 20)):
            result = (self.create if meals == 2 else self.update)(
                meals_per_day=meals, default_servings=servings
            )
            self.assertEqual(result.status_code, 201 if meals == 2 else 200)
            self.assertEqual((result.data["meals_per_day"], result.data["default_servings"]),
                             (meals, servings))

    def test_database_constraints(self):
        self.create()
        for field, value in (("height_cm", 0), ("current_weight_kg", -1), ("target_weight_kg", 0),
                             ("meals_per_day", 7), ("default_servings", 0)):
            with self.subTest(field=field), self.assertRaises(IntegrityError), transaction.atomic():
                UserProfile.objects.update(**{field: value})
        with self.assertRaises(IntegrityError), transaction.atomic():
            WeightHistory.objects.update(weight_kg=0)

    def test_initial_weight(self):
        self.create()
        record = WeightHistory.objects.get()
        self.assertEqual(record.user, self.user)
        self.assertEqual(record.weight_kg, 75)

    def test_unchanged_weight(self):
        self.create()
        self.update(current_weight_kg="75.0")
        self.update(meals_per_day=4)
        self.assertEqual(WeightHistory.objects.count(), 1)

    def test_weight_changes_newest_first(self):
        self.create()
        for weight in ("74.25", "75.00"):
            self.assertEqual(self.update(current_weight_kg=weight).status_code, 200)
        rows = self.client.get(HISTORY).json()
        self.assertEqual([r["weight_kg"] for r in rows], ["75.00", "74.25", "75.00"])
        self.assertGreaterEqual(rows[0]["recorded_at"], rows[-1]["recorded_at"])

    def test_history_failure_rolls_back_profile(self):
        self.create()
        with patch.object(WeightHistory.objects, "create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.update(current_weight_kg=80)
        self.assertEqual(UserProfile.objects.get().current_weight_kg, 75)
        self.assertEqual(WeightHistory.objects.count(), 1)
