from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import MealShare, NutritionSettings, TrainingDay, TrainingSchedule
from .services.distribution import GRAM_FIELDS, WEIGHTS, meal_layout, split_meals
from .services.macros import calculate_macros
from .services.planning import weekly_calories

PROFILE = "/api/v1/profile/"
SCHEDULE = PROFILE + "meal-schedule/"
ROOT = "/api/v1/nutrition/"
DIST = ROOT + "meal-distribution/"
TRAIN = ROOT + "training-schedule/"
DAY = ROOT + "daily-plan/"
WEEK = ROOT + "weekly-plan/"
OPTIONS = ROOT + "distribution-presets/"
CUSTOM = {"mode": "custom", "meals": [
    {"meal_type": "breakfast", "percentage": 20},
    {"meal_type": "lunch", "percentage": 40},
    {"meal_type": "dinner", "percentage": 40},
]}
CYCLING = dict(training_days=[1, 3, 5], calorie_cycling_enabled=True, training_day_extra_kcal=200)


class PlanningMathTests(SimpleTestCase):
    def test_a_and_d(self):
        for base, days, extra, training, rest, total in (
            (2400, [1, 3, 5], 200, 2600, 2250, 16800),
            (2200, [2, 6], 150, 2350, 2140, 15400),
        ):
            values = weekly_calories(base, days, True, extra, "automatic")
            self.assertEqual(values, [training if i in days else rest for i in range(1, 8)])
            self.assertEqual(sum(values), total)
            self.assertEqual(sum(values) / 7, base)

    def test_b_c(self):
        calories = Decimal(2400)
        macros = calculate_macros(calories, preset="balanced")
        meals = split_meals(*meal_layout(3, []), calories, macros)
        self.assertEqual([[row[k] for k in ("target_calories", *GRAM_FIELDS)] for row in meals],
                         [[720, 36, 90, 24], [840, 42, 105, 28], [840, 42, 105, 28]])
        layout = meal_layout(3, [], {"breakfast": 20, "lunch": 40, "dinner": 40})
        self.assertEqual([r["target_calories"] for r in split_meals(*layout, calories, macros)],
                         [480, 960, 960])

    def test_default_weights_total_100_before_normalization(self):
        self.assertEqual(set(WEIGHTS), set(range(2, 7)))
        for count, weights in WEIGHTS.items():
            with self.subTest(count=count):
                self.assertEqual(len(weights), count)
                self.assertEqual(sum(weights.values()), 100)

    def test_nonstandard_schedule_normalizes_relative_weights(self):
        rows = [{"meal_type": name} for name in ("morning_snack", "lunch", "dinner")]
        layout, weights = meal_layout(3, rows)
        self.assertEqual(weights, [10, 35, 35])
        self.assertEqual([row["percentage"] for row in layout["meals"]],
                         [Decimal("12.50"), Decimal("43.75"), Decimal("43.75")])

    def test_normalization_and_rounding(self):
        for count, expected in (
            (2, [50, 50]), (3, [30, 35, 35]), (4, [25, 35, 10, 30]),
            (5, [25, 10, 30, 10, 25]), (6, [20, 10, 30, 10, 25, 5]),
        ):
            layout, weights = meal_layout(count, [])
            self.assertEqual([row["percentage"] for row in layout["meals"]], list(map(Decimal, expected)))
            for calories in map(Decimal, ("2547.1875", "2400.01", "2674.546875")):
                macros = calculate_macros(calories, preset="high_protein")
                meals = split_meals(layout, weights, calories, macros)
                self.assertEqual(sum(row["target_calories"] for row in meals), calories)
                for key in GRAM_FIELDS:
                    self.assertEqual(sum(row[key] for row in meals), macros[key].quantize(Decimal(".01"), rounding="ROUND_HALF_UP"))

    def test_rest_remainder_and_limits(self):
        for n in range(1, 7):
            base = Decimal("2400.0175")
            values = weekly_calories(base, list(range(1, n + 1)), True, Decimal("100.01"), "preset")
            self.assertEqual(sum(values), 7 * base)
        for base, days, extra in ((5900, [1], 101), (1300, [1, 2, 3, 4, 5, 6], 50)):
            with self.assertRaises(ValueError):
                weekly_calories(base, days, True, extra, "automatic")


class PlanAPITests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("plan@example.com")
        self.login_as(self.user)
        self.profile()

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def profile(self):
        data = dict(birth_date="1997-04-12", sex="female", height_cm=170, current_weight_kg=65,
                    goal="maintain", activity_level="moderate")
        self.assertEqual(self.client.post(PROFILE, data, format="json").status_code, 201)

    def put(self, url, data, status=200):
        res = self.client.put(url, data, format="json")
        self.assertEqual(res.status_code, status, res.data)
        return res.json()

    def settings(self, status=200, **data):
        res = self.client.patch(ROOT + "settings/", data, format="json")
        self.assertEqual(res.status_code, status, res.data)

    def get(self, url, status=200):
        res = self.client.get(url)
        self.assertEqual(res.status_code, status, res.data)
        return res.json()

    def test_auth_and_presets(self):
        self.client.credentials()
        for url in (DIST, TRAIN, DAY, WEEK):
            self.get(url, 401)
        for url in (DIST, TRAIN):
            self.put(url, {}, 401)
        self.assertEqual(len(self.get(OPTIONS)["presets"]), 5)
        self.put(OPTIONS, {}, 405)

    def test_get_no_writes(self):
        for url in (DIST, TRAIN, DAY, WEEK):
            self.get(url)
        for model in (NutritionSettings, MealShare, TrainingSchedule, TrainingDay):
            self.assertFalse(model.objects.exists())

    def test_invalid_distribution(self):
        self.put(DIST, CUSTOM)
        before = self.get(DIST)
        for meals in ([], CUSTOM["meals"][:2], [CUSTOM["meals"][0]] * 3,
                      [dict(meal_type="unknown", percentage=20), *CUSTOM["meals"][1:]]):
            self.put(DIST, dict(mode="custom", meals=meals), 400)
        for value in (0, -1, "19.99", "20.01", "NaN"):
            meals = [dict(meal_type="breakfast", percentage=value), *CUSTOM["meals"][1:]]
            self.put(DIST, dict(mode="custom", meals=meals), 400)
        self.assertEqual(self.get(DIST), before)

    def test_schedule_change(self):
        self.put(DIST, CUSTOM)
        rows = [{"meal_type": name, "position": n, "scheduled_time": f"{n+9}:00:00"}
                for n, name in enumerate(("morning_snack", "lunch", "dinner"), 1)]
        self.put(SCHEDULE, rows)
        self.assertIn("automatic", self.get(DAY, 400)["detail"])
        self.get(DIST, 400)
        self.assertEqual(MealShare.objects.count(), 3)
        layout = self.put(DIST, {"mode": "automatic"})
        for row, expected in zip(layout["meals"], rows):
            self.assertEqual({key: row[key] for key in expected}, expected)
        self.assertEqual(sum(row["percentage"] for row in layout["meals"]), 100)

    def test_count_change(self):
        self.put(DIST, CUSTOM)
        self.assertEqual(self.client.patch(PROFILE, {"meals_per_day": 2}, format="json").status_code, 200)
        self.get(WEEK, 400)
        self.assertEqual(MealShare.objects.count(), 3)
        self.put(DIST, {"mode": "automatic"})
        self.assertEqual(len(self.get(DAY)["meals"]), 2)

    def test_training_validation(self):
        for days in ([], list(range(1, 8)), [1, 1], [0], [8], [1.5]):
            self.put(TRAIN, CYCLING | {"training_days": days}, 400)
        for extra in (None, 0, -1, 6000, "Infinity"):
            self.put(TRAIN, CYCLING | {"training_day_extra_kcal": extra}, 400)
        self.assertFalse(TrainingSchedule.objects.exists())

    def test_disabled_and_automatic(self):
        before = self.get(WEEK)
        self.put(TRAIN, {"training_days": list(range(1, 8))})
        after = self.get(WEEK)
        self.assertEqual(after["training_day_count"], 7)
        for day in after["days"]:
            self.assertEqual(day["calorie_difference"], 0)
        self.put(TRAIN, CYCLING)
        self.assertEqual(self.get(WEEK)["planned_weekly_calories"], before["baseline_weekly_calories"])

    def test_year_boundary_and_manual_week(self):
        self.settings(calorie_mode="manual", manual_calories=2400)
        self.put(TRAIN, CYCLING)
        week = self.get(WEEK + "?date=2025-01-01")
        self.assertEqual((week["week_start"], week["week_end"]), ("2024-12-30", "2025-01-05"))
        self.assertEqual(week["planned_weekly_calories"], 16800)
        self.assertEqual(week["average_daily_calories"], 2400)
        for day in week["days"]:
            self.assertEqual(self.get(DAY + "?date=" + day["date"]), day)
            self.assertEqual(day["adjusted_calories"], 2600 if day["weekday"] in [1, 3, 5] else 2250)
            for key in GRAM_FIELDS:
                self.assertAlmostEqual(sum(row[key] for row in day["meals"]), day["macro_targets"][key])
        self.assertEqual(self.get(ROOT + "targets/")["target_calories"], 2400)

    def test_dates(self):
        for raw in ("", "2025-02-29", "20250101", "2025-1-1", "9999-12-31", "2025-01-01&date=2025-01-02"):
            self.get(DAY + "?date=" + raw, 400)
        with patch("nutrition.plan_views.timezone.localdate", return_value=date(2024, 2, 29)):
            self.assertEqual(self.get(DAY)["date"], "2024-02-29")

    def test_custom_grams_both_directions(self):
        self.settings(calorie_mode="manual", manual_calories=2400)
        fixed = dict(macro_mode="custom_grams", protein_grams=120, carbohydrate_grams=300, fat_grams=80)
        self.settings(**fixed)
        self.assertIn("custom_percentage", self.put(TRAIN, CYCLING, 400)["detail"])
        self.assertEqual(self.get(DAY)["macro_targets"]["protein_grams"], 120)
        self.settings(macro_mode="automatic")
        self.put(TRAIN, CYCLING)
        self.settings(400, **fixed)
        self.settings(400, manual_calories=1300)
        self.assertEqual(self.get(DAY)["base_calories"], 2400)

    def test_percentages_and_dietary(self):
        self.put(TRAIN, CYCLING)
        self.settings(macro_mode="preset", macro_preset="high_protein")
        self.assertEqual(self.get(DAY)["macro_targets"]["protein_percentage"], 30)
        self.settings(macro_mode="custom_percentage", protein_percentage=40,
                      carbohydrate_percentage=30, fat_percentage=30)
        for day in self.get(WEEK)["days"]:
            self.assertEqual(day["macro_targets"]["protein_percentage"], 40)
            self.assertTrue(any("AMDR" in warning for warning in day["warnings"]))
        dietary = dict(diet_type="omnivore", special_diets=[{"code": "ketogenic", "mode": "strict"}])
        self.client.post(PROFILE + "dietary/", dietary, format="json")
        self.assertIn("ketogenic", self.get(WEEK, 400)["detail"])

    def test_isolation_and_servings(self):
        self.put(TRAIN, CYCLING)
        self.put(DIST, CUSTOM)
        original = self.get(DAY)
        self.client.patch(PROFILE, {"default_servings": 5}, format="json")
        self.assertEqual(original, self.get(DAY))
        self.login_as(get_user_model().objects.create_user("second@example.com"))
        self.get(DAY, 404)
        self.profile()
        self.assertEqual(self.get(TRAIN)["training_days"], [])
        self.assertEqual(self.get(DIST)["mode"], "automatic")
        self.put(TRAIN, CYCLING | {"user": str(self.user.pk)}, 400)

    def test_atomic_rollback(self):
        self.put(TRAIN, CYCLING)
        self.put(DIST, CUSTOM)
        before = self.get(DIST)
        with patch.object(TrainingDay.objects, "bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.put(TRAIN, {"training_days": [7]})
        with patch.object(MealShare.objects, "bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.put(DIST, CUSTOM)
        self.assertEqual(self.get(TRAIN), CYCLING)
        self.assertEqual(self.get(DIST), before)

    def test_query_budget(self):
        self.put(TRAIN, CYCLING)
        self.client.post(PROFILE + "dietary/", {"diet_type": "vegan"}, format="json")
        with CaptureQueriesContext(connection) as daily:
            self.get(DAY)
        with CaptureQueriesContext(connection) as weekly:
            self.get(WEEK)
        self.assertEqual(len(weekly), len(daily))
        self.assertLessEqual(len(weekly), 15)
