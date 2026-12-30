from datetime import date, datetime, timedelta, timezone as tz
from decimal import Decimal
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import CalculationSnapshot, HydrationSettings, ScientificReference, WaterGoalVersion, WaterIntake
from .services.hydration import day_result
from .services.nutrients import nutrient_summary, nutrient_targets

ROOT = "/api/v1/nutrition/"
WATER = ROOT + "hydration/"
SETTINGS = WATER + "settings/"
ENTRIES = WATER + "entries/"
DAILY = WATER + "daily/"
HISTORY = WATER + "history/"
CHART = ROOT + "analytics/charts/"
TARGETS = ROOT + "nutrients/targets/"
SUMMARY = ROOT + "nutrients/summary/"


class NutrientTests(SimpleTestCase):
    def test_a_b(self):
        for total, goal, left, excess, raw, shown in (
            (1330, 2500, 1170, 0, "53.2", "53.2"), (2250, 2000, 0, 250, "112.5", "100"),
        ):
            result = day_result(date.today(), total, goal)
            self.assertEqual(result["remaining_ml"], left)
            self.assertEqual(result["excess_ml"], excess)
            self.assertEqual(result["raw_progress_percentage"], Decimal(raw))
            self.assertEqual(result["display_progress_percentage"], Decimal(shown))

    def test_c_d(self):
        for calories, fat, sugar in ((2400, Decimal(240)/9, 60), (1800, 20, 45)):
            refs = nutrient_targets(calories)
            self.assertEqual(refs["dietary_fiber_g"]["value"], 25)
            self.assertEqual(refs["sodium_mg"]["value"], 2000)
            self.assertEqual(refs["saturated_fat_g"]["value"], fat)
            self.assertEqual(refs["added_sugars_g"]["value"], sugar)
            self.assertEqual(refs["free_sugars_g"]["value"], sugar)
            self.assertIsNone(refs["total_sugars_g"]["value"])

    def test_strict_and_inclusive_boundaries(self):
        provider = Mock()
        provider.daily_totals.return_value = dict(dietary_fiber_g=25, sodium_mg=2000, saturated_fat_g=20,
                                                 free_sugars_g=45, added_sugars_g=45, total_sugars_g=70)
        result = nutrient_summary(nutrient_targets(1800), 1, date.today(), provider)["nutrients"]
        self.assertEqual(result["dietary_fiber_g"]["status"], "minimum_met")
        self.assertEqual(result["saturated_fat_g"]["status"], "within_limit")
        for field in ("free_sugars_g", "added_sugars_g", "sodium_mg"):
            self.assertEqual(result[field]["status"], "at_or_above_limit")
        self.assertEqual(result["total_sugars_g"]["status"], "informational")
        self.assertIsNone(result["total_sugars_g"]["remaining"])

    def test_precision_and_missing_values(self):
        provider = Mock()
        provider.daily_totals.return_value = {"saturated_fat_g": Decimal("26.667"),
                                             "added_sugars_g": 0, "sodium_mg": None}
        result = nutrient_summary(nutrient_targets(2400), 1, date.today(), provider)["nutrients"]
        self.assertEqual(result["saturated_fat_g"]["status"], "above_limit")
        self.assertEqual(result["added_sugars_g"]["remaining"], 60)
        for field in ("free_sugars_g", "total_sugars_g", "sodium_mg", "dietary_fiber_g"):
            self.assertIsNone(result[field]["consumed"])
            self.assertIsNone(result[field]["remaining"])
            self.assertEqual(result[field]["status"], "unknown")


class HydrationTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("water@example.com")
        self.login_as(self.user)

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def get(self, path, status=200, **params):
        result = self.client.get(path, params)
        self.assertEqual(result.status_code, status, result.data)
        return result.json()

    def add(self, amount, status=201, **fields):
        result = self.client.post(ENTRIES, dict(amount_ml=amount, **fields), format="json")
        self.assertEqual(result.status_code, status, result.data)
        return result.json()

    def settings(self, status=200, **fields):
        result = self.client.patch(SETTINGS, fields, format="json")
        self.assertEqual(result.status_code, status, result.data)
        return result.json()

    def test_defaults_and_read_only(self):
        defaults = self.get(SETTINGS)
        self.assertIsNone(defaults["daily_water_goal_ml"])
        self.assertEqual(defaults["quick_add_ml"], [100, 200, 250, 330, 500, 750, 1000])
        self.assertIsNone(self.get(DAILY)["total_ml"])
        self.assertEqual(self.get(ENTRIES)["count"], 0)
        self.assertIsNone(self.get(HISTORY)["summary"]["daily_average_ml"])
        self.assertEqual(self.get(CHART, metric="water_intake_ml")["data_points"], [])
        for model in (HydrationSettings, WaterIntake, WaterGoalVersion, CalculationSnapshot):
            self.assertFalse(model.objects.exists())

    def test_multiple_without_profile(self):
        self.settings(daily_water_goal_ml=2500)
        for value in [250, 500, 330, 250]:
            self.add(value)
        result = self.get(DAILY)
        self.assertEqual(result["total_ml"], 1330)
        self.assertEqual(result["remaining_ml"], 1170)
        self.assertEqual(result["display_progress_percentage"], 53.2)
        self.assertFalse(result["goal_reached"])
        self.assertEqual(self.get(ENTRIES, page_size=2)["count"], 4)

    def test_edit_delete_and_excess(self):
        entry = self.add(250)
        self.assertIsNone(self.get(DAILY)["raw_progress_percentage"])
        self.settings(daily_water_goal_ml=2000)
        path = ENTRIES + entry["id"] + "/"
        self.assertEqual(self.client.patch(path, {"amount_ml": 2250}, format="json").status_code, 200)
        self.assertEqual(self.get(DAILY)["excess_ml"], 250)
        self.assertEqual(self.get(HISTORY)["summary"]["days_goal_reached"], 1)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertIsNone(self.get(DAILY)["total_ml"])

    def test_idempotency(self):
        key = str(uuid4())
        entry = self.add(237, client_request_id=key)
        self.assertEqual(self.add(237, 200, client_request_id=key), entry)
        self.add(300, 409, client_request_id=key)
        self.assertEqual(self.get(ENTRIES)["count"], 1)
        self.assertEqual(self.client.patch(ENTRIES + entry["id"] + "/",
                                          {"client_request_id": "other"}, format="json").status_code, 400)

    @timezone.override("America/Chicago")
    def test_retry_during_repeated_hour(self):
        fields = dict(client_request_id=str(uuid4()), consumed_at="2024-11-03T01:30:00-05:00")
        first = self.add(250, **fields)
        self.assertEqual(self.add(250, 200, **fields), first)
        fields["consumed_at"] = "2024-11-03T01:30:00-06:00"
        self.add(250, 409, **fields)

    def test_invalid_amounts_and_dates(self):
        for amount in (0, -1, 3001, 1.5, None):
            self.add(amount, 400)
        future = (timezone.now() + timedelta(days=1)).isoformat()
        self.add(200, 400, consumed_at=future)
        self.settings(400, daily_water_goal_ml=0)
        self.settings(400, daily_water_goal_ml=-1)
        self.add(250, 400, user=str(uuid4()))
        self.get(DAILY, 400, date="2024-02-31")
        self.get(ENTRIES, 400, date="2024-01-01", range=7)
        self.get(HISTORY, 400, aggregation="yearly")
        self.assertFalse(WaterIntake.objects.exists())

    def test_disabled(self):
        self.settings(daily_water_goal_ml=1500)
        self.settings(tracking_enabled=False)
        self.add(200, 400)
        self.assertEqual(self.get(SETTINGS)["daily_water_goal_ml"], 1500)
        self.settings(tracking_enabled=True)
        self.add(200)

    @timezone.override("Europe/Istanbul")
    def test_historical_goals_and_midnight(self):
        with patch("django.utils.timezone.now", return_value=datetime(2025, 1, 2, 9, tzinfo=tz.utc)):
            self.settings(daily_water_goal_ml=2000)
        self.settings(daily_water_goal_ml=2500)
        self.add(150, consumed_at="2025-01-01T20:59:59Z")
        self.add(500, consumed_at="2025-01-01T21:00:00Z")
        self.assertEqual(self.get(ENTRIES, date="2025-01-02")["count"], 1)
        self.assertIsNone(self.get(DAILY, date="2025-01-01")["daily_water_goal_ml"])
        self.assertEqual(self.get(DAILY, date="2025-01-02")["raw_progress_percentage"], 25)
        self.settings(daily_water_goal_ml=None)
        self.assertIsNone(self.get(DAILY)["daily_water_goal_ml"])
        self.assertEqual(self.get(HISTORY)["results"][0]["daily_water_goal_ml"], 2000)
        self.assertEqual(WaterGoalVersion.objects.count(), 2)

    def test_water_history_and_charts(self):
        for day, amount in (("01-01", 200), ("01-01", 100), ("01-03", 500), ("02-01", 700)):
            self.add(amount, consumed_at=f"2025-{day}T12:00:00Z")
        params = {"range": "custom", "start_date": "2025-01-01", "end_date": "2025-02-01"}
        history = self.get(HISTORY, **params, page_size=1)
        self.assertEqual(history["count"], 3)
        self.assertEqual(history["summary"]["calendar_days"], 32)
        self.assertEqual(history["summary"]["recorded_days"], 3)
        self.assertEqual(history["summary"]["daily_average_ml"], 500)
        for grouping, expected in (("daily", [300, 500, 700]), ("weekly", [800, 700]), ("monthly", [800, 700])):
            chart = self.get(CHART, **params, metric="water_intake_ml", aggregation=grouping)
            self.assertEqual([p["value"] for p in chart["data_points"]], expected)
            rows = self.get(HISTORY, **params, aggregation=grouping)["results"]
            self.assertEqual([r["total_ml"] for r in rows], expected[::-1])

    def test_isolation(self):
        entry = self.add(500, client_request_id="one")
        self.settings(daily_water_goal_ml=2100)
        self.login_as(get_user_model().objects.create_user("other-water@example.com"))
        self.assertEqual(self.get(ENTRIES)["count"], 0)
        self.assertIsNone(self.get(DAILY)["daily_water_goal_ml"])
        path = ENTRIES + entry["id"] + "/"
        self.assertEqual(self.client.patch(path, {"amount_ml": 50}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(path).status_code, 404)
        self.add(500, client_request_id="one")

    def test_auth(self):
        self.client.credentials()
        for path in (SETTINGS, DAILY, HISTORY, ENTRIES, TARGETS, SUMMARY):
            self.get(path, 401)
        self.settings(401, tracking_enabled=True)
        self.add(200, 401)
        path = ENTRIES + str(uuid4()) + "/"
        self.assertEqual(self.client.patch(path, {}).status_code, 401)
        self.assertEqual(self.client.delete(path).status_code, 401)

    def test_query_budget(self):
        self.settings(daily_water_goal_ml=2000)
        WaterIntake.objects.bulk_create([
            WaterIntake(user=self.user, amount_ml=200, consumed_at=timezone.now() - timedelta(days=i))
            for i in range(50)
        ])
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.get(HISTORY)["count"], 50)
        self.assertLessEqual(len(queries), 3)

    def test_nutrients_plan_integration(self):
        self.get(TARGETS, 404)
        data = dict(birth_date="2000-01-01", sex="male", height_cm=178, current_weight_kg=85,
                    activity_level="light", goal="maintain")
        self.assertEqual(self.client.post("/api/v1/profile/", data, format="json").status_code, 201)
        settings = {"calorie_mode": "manual", "manual_calories": 2400}
        self.assertEqual(self.client.patch(ROOT + "settings/", settings, format="json").status_code, 200)
        training = dict(training_days=[1, 3, 5], calorie_cycling_enabled=True, training_day_extra_kcal=200)
        self.assertEqual(self.client.put(ROOT + "training-schedule/", training, format="json").status_code, 200)
        before = CalculationSnapshot.objects.count()
        for day, energy in (("2025-01-01", 2600), ("2025-01-02", 2250)):
            result = self.get(SUMMARY, date=day)
            self.assertEqual(result["adjusted_calories"], energy)
            self.assertEqual(result["nutrients"]["free_sugars_g"]["value"], energy / 40)
            self.assertFalse(result["tracking_available"])
            for nutrient in result["nutrients"].values():
                self.assertIsNone(nutrient["consumed"])
                self.assertIsNone(nutrient["remaining"])
        self.assertEqual(CalculationSnapshot.objects.count(), before)
        original = self.get(TARGETS)
        self.client.patch("/api/v1/profile/", {"default_servings": 8}, format="json")
        self.assertEqual(self.get(TARGETS), original)
        self.client.patch("/api/v1/profile/", {"sex": "unspecified"}, format="json")
        self.get(SUMMARY, 400)

    def test_sources(self):
        refs = {ref["reference_slug"] for ref in nutrient_targets(2400).values()}
        refs.update(self.get(SETTINGS)["reference_slugs"])
        self.assertEqual(refs, {"efsa-water-2010", "who-healthy-diet", "fda-added-sugars"})
        self.assertEqual(ScientificReference.objects.filter(slug__in=refs).count(), 3)
