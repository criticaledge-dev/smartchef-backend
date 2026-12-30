from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, connection, connections, transaction
from django.test import SimpleTestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from profiles.models import UserProfile, WeightHistory

from .models import CalculationSnapshot, GoalPeriod
from .services.analytics import midnight
from .services.history import capture, fingerprint
from .services.progress import progress, trend

ROOT = "/api/v1/nutrition/"
PROFILE = "/api/v1/profile/"
HISTORY = ROOT + "history/"
MANUAL = HISTORY + "snapshot/"
PROGRESS = ROOT + "progress/"
GOALS = ROOT + "goals/history/"
WEIGHT = ROOT + "analytics/weight/"
TREND = ROOT + "analytics/trend/"
CHART = ROOT + "analytics/charts/"
DATA = dict(birth_date="1998-04-01", height_cm=178, current_weight_kg=85,
            target_weight_kg=75, sex="male", activity_level="light", goal="lose_weight")


class ProgressTests(SimpleTestCase):
    def test_exact_crossing_with_recurring_daily_slope(self):
        start = date(2026, 1, 1)
        period = SimpleNamespace(goal_type="lose_weight", starting_weight_kg=85,
                                 target_weight_kg=Decimal("83.68"), status="active")
        points = [(start + timedelta(weeks=i), 85 - Decimal("0.11") * i) for i in range(7)]
        result = trend(points, period, points[-1][1], points[-1][0])
        self.assertEqual(result["estimated_goal_date"], start + timedelta(weeks=12))

    def test_reference_a_to_d(self):
        for goal, start, current, target, raw, shown in (
            ("lose_weight", 85, 81, 75, 40, 40), ("gain_weight", 60, 64, 70, 40, 40),
            ("lose_weight", 85, 87, 75, -20, 0), ("lose_weight", 85, 74, 75, 110, 100),
        ):
            result = progress(goal, start, current, target)
            self.assertEqual(result["raw_progress_percentage"], raw)
            self.assertEqual(result["display_progress_percentage"], shown)
            self.assertEqual(result["goal_reached"], raw >= 100)

    def test_no_percentage(self):
        for goal, target in (("maintain", 70), ("build_muscle", 90), ("lose_weight", None),
                             ("lose_weight", 85), ("gain_weight", 75)):
            result = progress(goal, 85, 82, target)
            self.assertIsNone(result["raw_progress_percentage"])
            self.assertTrue(result["explanation"])

    def test_reference_e(self):
        start = date(2026, 1, 1)
        period = SimpleNamespace(goal_type="lose_weight", starting_weight_kg=85,
                                 target_weight_kg=75, status="active")
        points = [(start + timedelta(days=4*i), Decimal(kg)) for i, kg in
                  enumerate(["85", "84.6", "84.2", "83.8", "83.4", "83", "82.6"])]
        result = trend(points, period, points[-1][1], points[-1][0])
        self.assertEqual(result["trend_kg_per_week"], Decimal("-0.7"))
        self.assertEqual(result["estimated_goal_date"], start + timedelta(days=100))

    def test_estimate_guards(self):
        today = date(2026, 6, 30)
        period = SimpleNamespace(goal_type="lose_weight", starting_weight_kg=85,
                                 target_weight_kg=75, status="active")
        for n, step, delta, reason in ((6, 5, "-0.1", "insufficient_data"),
                                       (7, 3, "-0.1", "insufficient_data"),
                                       (7, 4, "0", "near_zero_slope"),
                                       (7, 4, "0.1", "wrong_direction"),
                                       (7, 4, "-0.01", "projection_too_distant")):
            points = [(today - timedelta(days=(n-i-1)*step), 85 + Decimal(delta)*i) for i in range(n)]
            result = trend(points, period, points[-1][1], today)
            self.assertEqual(result["unavailable_reason"], reason)
            self.assertIsNone(result["estimated_goal_date"])
        self.assertEqual(trend([], period, 74, today)["unavailable_reason"], "goal_reached")
        period.target_weight_kg = None
        self.assertEqual(trend([], period, 80, today)["unavailable_reason"], "missing_target")
        period.goal_type = "maintain"
        self.assertEqual(trend([], period, 80, today)["unavailable_reason"], "unsupported_goal")

    def test_canonical(self):
        self.assertEqual(fingerprint({"x": Decimal("85.00"), "y": 1}),
                         fingerprint({"y": 1, "x": Decimal("85")}))


class HistoryTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("history@example.com")
        self.login_as(self.user)

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def create(self, **changes):
        res = self.client.post(PROFILE, DATA | changes, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return res

    def update(self, **changes):
        res = self.client.patch(PROFILE, changes, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        return res

    def get(self, path, status=200, **query):
        res = self.client.get(path, query)
        self.assertEqual(res.status_code, status, res.data)
        return res.json()

    def test_snapshot_privacy_and_immutability(self):
        self.create()
        snapshot = CalculationSnapshot.objects.get()
        path = HISTORY + str(snapshot.pk) + "/"
        old = self.get(path)
        self.assertEqual(old["profile_snapshot"]["current_weight_kg"], "85")
        self.assertIn("energy", old["formula_versions"])
        self.assertIn("dri-2023", old["reference_slugs"])
        for excluded in ("email", "birth_date", "password", "first_name", "access_token", "input_fingerprint"):
            self.assertNotIn(excluded, str(old))
        self.assertIsInstance(old["macro_result"]["protein_grams"], str)
        self.update(current_weight_kg="81.25")
        with patch("nutrition.services.history.calculate_energy", side_effect=AssertionError):
            self.assertEqual(self.get(path), old)
        for method in ("patch", "put", "delete"):
            self.assertEqual(getattr(self.client, method)(path).status_code, 405)

    def test_aba_and_duplicates(self):
        self.create()
        self.update(default_servings=4, current_weight_kg="85.00")
        self.assertEqual(self.client.post(MANUAL, {}).status_code, 200)
        self.assertEqual(CalculationSnapshot.objects.count(), 1)
        self.update(current_weight_kg=84)
        self.update(current_weight_kg=85)
        hashes = list(CalculationSnapshot.objects.values_list("input_fingerprint", flat=True))
        self.assertEqual(len(hashes), 3)
        self.assertEqual(hashes[0], hashes[2])
        self.assertNotEqual(hashes[0], hashes[1])

    def test_method_macro_diet_and_partial(self):
        self.create()
        for change in ({"preferred_energy_method": "mifflin_activity"},
                       {"calorie_mode": "manual", "manual_calories": 2400},
                       {"macro_mode": "preset", "macro_preset": "high_protein"}):
            self.assertEqual(self.client.patch(ROOT + "settings/", change, format="json").status_code, 200)
        self.assertEqual(CalculationSnapshot.objects.count(), 4)
        self.client.post(PROFILE + "dietary/", {"diet_type": "omnivore", "allergies": ["milk"]}, format="json")
        self.assertEqual(CalculationSnapshot.objects.count(), 4)
        self.client.patch(PROFILE + "dietary/", {"special_diets": [{"code": "ketogenic", "mode": "strict"}]},
                          format="json")
        latest = CalculationSnapshot.objects.first()
        self.assertIsNone(latest.macro_result)
        self.assertTrue(latest.calorie_target_result)
        self.assertIn("ketogenic", str(latest.warnings))
        self.assertEqual(self.get(CHART, metric="protein_target")["data_points"], [])

    def test_missing_and_unsupported(self):
        self.get(PROGRESS, 404)
        self.assertEqual(self.client.post(MANUAL, {}).status_code, 400)
        self.assertEqual(self.create(sex="unspecified")["X-Calculation-Snapshot"], "unavailable")
        self.update(birth_date="2020-01-01")
        self.assertFalse(CalculationSnapshot.objects.exists())
        self.assertIsNone(self.get(WEIGHT, range="custom", start_date="2000-01-01",
                                   end_date="2000-01-02")["average_weight"])

    def test_backfill_and_manual(self):
        UserProfile.objects.create(user=self.user, **DATA)
        self.assertEqual(self.client.post(MANUAL, {}).status_code, 201)
        self.assertEqual(self.client.post(MANUAL, {"effective_date": "2000-01-01"}).status_code, 400)
        other = get_user_model().objects.create_user("legacy@example.com")
        UserProfile.objects.create(user=other, **DATA)
        for _ in range(2):
            call_command("backfill_snapshots", stdout=StringIO())
        self.assertEqual(CalculationSnapshot.objects.count(), 2)
        self.assertEqual(GoalPeriod.objects.count(), 2)
        self.assertEqual(CalculationSnapshot.objects.get(user=other).effective_date, timezone.localdate())

    def test_failed_manual_capture_does_not_start_goal(self):
        UserProfile.objects.create(user=self.user, **(DATA | {"sex": "unspecified"}))
        self.assertEqual(self.client.post(MANUAL, {}).status_code, 400)
        self.assertFalse(GoalPeriod.objects.exists())
        self.assertFalse(CalculationSnapshot.objects.exists())

    def test_transaction_rollback(self):
        self.create()
        with transaction.atomic():
            self.update(goal="gain_weight", current_weight_kg=86, target_weight_kg=90)
            transaction.set_rollback(True)
        self.assertEqual(GoalPeriod.objects.get().goal_type, "lose_weight")
        self.assertEqual(CalculationSnapshot.objects.count(), 1)
        self.assertEqual(WeightHistory.objects.count(), 1)

    def test_periods(self):
        self.create()
        self.update(current_weight_kg=81)
        self.assertEqual(self.get(PROGRESS)["raw_progress_percentage"], 40)
        self.update(target_weight_kg=70)
        self.assertEqual(self.get(PROGRESS)["starting_weight"], 81)
        self.update(goal="gain_weight", target_weight_kg=90, current_weight_kg=80)
        self.assertEqual(GoalPeriod.objects.filter(status="replaced").count(), 2)
        self.assertEqual(self.get(PROGRESS)["starting_weight"], 80)
        self.update(current_weight_kg=91)
        self.assertEqual(self.get(PROGRESS)["goal_status"], "completed")
        self.assertEqual(self.get(TREND)["unavailable_reason"], "goal_reached")
        self.update(current_weight_kg=92)
        self.assertEqual(self.get(GOALS)["count"], 3)

    def test_active_constraint(self):
        self.create()
        with self.assertRaises(IntegrityError), transaction.atomic():
            GoalPeriod.objects.create(user=self.user, goal_type="maintain", starting_weight_kg=80)

    def test_analytics_and_charts(self):
        for day, hour, weight in ((1, 9, 87), (1, 12, 85), (4, 9, 83), (35, 10, 79)):
            stamp = midnight(date(2025, 1, 1) + timedelta(days=day-1)) + timedelta(hours=hour)
            WeightHistory.objects.create(user=self.user, recorded_at=stamp, weight_kg=weight)
        summary = self.get(WEIGHT, range="all")
        self.assertEqual(summary["measurement_count"], 4)
        self.assertEqual(summary["distinct_measurement_days"], 3)
        self.assertEqual(summary["total_change"], -6)
        self.assertEqual(summary["monthly_average"][0]["value"], 84)
        self.assertEqual(summary["weekly_average"][0]["date"], "2024-12-30")
        for grouping, count in (("daily", 3), ("weekly", 2), ("monthly", 2)):
            result = self.get(CHART, metric="weight", aggregation=grouping)
            self.assertEqual(len(result["data_points"]), count)
        filtered = self.get(WEIGHT, range="custom", start_date="2025-01-04", end_date="2025-01-04")
        self.assertEqual(filtered["measurement_count"], 1)
        self.assertEqual(filtered["latest_weight"], 83)
        self.get(WEIGHT, 400, range="custom")
        self.get(WEIGHT, 400, range="15")
        self.get(CHART, 400, metric="consumed_calories")
        for days in (7, 30, 90, 180, 365):
            self.assertEqual(self.get(WEIGHT, range=days)["end_date"], timezone.localdate().isoformat())

    def test_trend_window(self):
        self.create()
        today = timezone.localdate()
        period = GoalPeriod.objects.get()
        period.started_at = midnight(today - timedelta(days=40))
        period.save()
        WeightHistory.objects.filter(user=self.user).update(recorded_at=midnight(today - timedelta(days=95)))
        for offset in (41, 25, 21, 17, 13, 9, 5, 1):
            WeightHistory.objects.create(user=self.user, weight_kg=Decimal(80) + Decimal(offset)/10,
                                         recorded_at=midnight(today - timedelta(days=offset)))
        result = self.get(TREND)
        self.assertEqual(result["sample_count"], 7)
        self.assertEqual(result["observation_days"], 24)
        self.assertEqual(result["trend_kg_per_week"], -0.7)
        self.assertTrue(result["estimate_available"])

    def test_get_no_writes_and_charts(self):
        self.create()
        self.update(current_weight_kg=81)
        for metric in ("estimated_energy", "calorie_target", "protein_target", "carbohydrate_target",
                       "fat_target", "goal_progress", "weight"):
            points = self.get(CHART, metric=metric)["data_points"]
            self.assertEqual(len(points), 1)
            if metric == "goal_progress":
                self.assertEqual(points[0]["value"], 40)
        for path in (HISTORY, GOALS, PROGRESS, WEIGHT, TREND):
            self.get(path)
        self.assertEqual(CalculationSnapshot.objects.count(), 2)
        self.assertEqual(GoalPeriod.objects.count(), 1)

    def test_pagination_and_queries(self):
        self.create()
        for kg in (84, 83, 82):
            self.update(current_weight_kg=kg)
        result = self.get(HISTORY, page_size=2, page=2, ordering="calculated_at")
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["results"][0]["profile_snapshot"]["current_weight_kg"], "83")
        self.assertEqual(self.get(HISTORY, end_date="2000-01-01")["count"], 0)
        with CaptureQueriesContext(connection) as queries:
            self.get(HISTORY)
        self.assertLessEqual(len(queries), 3)
        with CaptureQueriesContext(connection) as queries:
            self.get(CHART, metric="goal_progress")
        self.assertLessEqual(len(queries), 3)

    def test_isolation_and_auth(self):
        self.create()
        detail = HISTORY + str(CalculationSnapshot.objects.get().pk) + "/"
        self.login_as(get_user_model().objects.create_user("other-history@example.com"))
        self.get(detail, 404)
        self.assertEqual(self.get(HISTORY)["count"], 0)
        self.assertEqual(self.get(GOALS)["count"], 0)
        self.assertEqual(self.get(WEIGHT)["measurement_count"], 0)
        self.assertEqual(self.get(CHART, metric="weight")["data_points"], [])
        self.client.credentials()
        for path in (HISTORY, detail, PROGRESS, GOALS, WEIGHT, TREND, CHART):
            self.get(path, 401)
        self.assertEqual(self.client.post(MANUAL, {}).status_code, 401)


class ConcurrentCaptureTests(TransactionTestCase):
    def test_serialized_capture(self):
        user = get_user_model().objects.create_user("race@example.com")
        UserProfile.objects.create(user=user, **DATA)
        barrier = Barrier(2)

        def run():
            try:
                barrier.wait(timeout=10)
                return capture(user.pk, "manual")[1]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: run(), range(2)))
        self.assertCountEqual(results, [True, False])
        self.assertEqual(CalculationSnapshot.objects.count(), 1)
        self.assertEqual(GoalPeriod.objects.count(), 1)
