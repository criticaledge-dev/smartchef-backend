from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .dietary import split_preferences
from .kitchen import STUDENT_SIGNALS, split_kitchen_preferences
from .models import DietaryPreferences, Equipment, KitchenPreferences, MealSchedule

PROFILE = "/api/v1/profile/"
KITCHEN = PROFILE + "kitchen/"
OPTIONS = KITCHEN + "options/"
SCHEDULE = PROFILE + "meal-schedule/"
MEALS = [
    {"meal_type": "breakfast", "scheduled_time": "08:00:00", "position": 1},
    {"meal_type": "lunch", "scheduled_time": "12:30:00", "position": 2},
    {"meal_type": "dinner", "scheduled_time": "19:00:00", "position": 3},
]


class KitchenTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("kitchen@example.com")
        cls.other = get_user_model().objects.create_user("other@example.com")

    def setUp(self):
        self.login_as(self.user)

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def create(self, **changes):
        return self.client.post(KITCHEN, {"cooking_skill": "beginner"} | changes, format="json")

    def update(self, **changes):
        return self.client.patch(KITCHEN, changes, format="json")

    def profile(self, count=3):
        data = dict(birth_date="2000-01-01", height_cm=175, current_weight_kg=75,
                    sex="unspecified", activity_level="light", goal="maintain", meals_per_day=count)
        self.assertEqual(self.client.post(PROFILE, data, format="json").status_code, 201)

    def put(self, meals):
        return self.client.put(SCHEDULE, meals, format="json")

    def test_jwt_required(self):
        self.client.credentials()
        for response in (self.client.get(KITCHEN), self.create(), self.update(student_mode=True),
                         self.client.get(OPTIONS), self.client.get(SCHEDULE), self.put([])):
            self.assertEqual(response.status_code, 401)

    def test_create_read_duplicate(self):
        self.assertEqual(self.client.get(KITCHEN).status_code, 404)
        self.assertEqual(self.update(student_mode=True).status_code, 404)
        created = self.create()
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.json(), self.client.get(KITCHEN).json())
        self.assertEqual(created.data["currency"], "TRY")
        self.assertEqual(created.data["meal_prep_days"], 1)
        self.assertIsNone(created.data["daily_budget"])
        for field in ("student_mode", "minimal_cleanup", "meal_prep_enabled"):
            self.assertFalse(created.data[field])
        self.assertEqual(self.create().status_code, 400)

    def test_equipment_partial_and_clear(self):
        self.assertIsNone(self.create().data["available_equipment"])
        self.assertNotIn("available_equipment", self.signals()["hard"])
        self.update(available_equipment=["stove", "oven"])
        result = self.update(minimal_cleanup=True)
        self.assertCountEqual(result.data["available_equipment"], ["stove", "oven"])
        self.assertTrue(result.data["minimal_cleanup"])
        self.assertEqual(self.update(available_equipment=[]).data["available_equipment"], [])
        self.assertEqual(self.signals()["hard"]["available_equipment"], [])
        self.assertIsNone(self.update(available_equipment=None).data["available_equipment"])
        self.assertNotIn("available_equipment", self.signals()["hard"])

    def test_bad_equipment_and_choices(self):
        for field, value in (("available_equipment", ["oven", "oven"]),
                             ("available_equipment", ["unknown"]), ("currency", "USD"),
                             ("cooking_skill", "chef"), ("equipment_known", True)):
            with self.subTest(field=field):
                self.assertEqual(self.create(**{field: value}).status_code, 400)

    def test_time_and_budget(self):
        self.create(daily_budget="125.45", max_cooking_minutes=1, max_prep_minutes=10)
        for field in ("max_prep_minutes", "max_cooking_minutes", "daily_budget"):
            for value in (0, -1):
                self.assertEqual(self.update(**{field: value}).status_code, 400)
        self.assertEqual(self.update(daily_budget="10.123").status_code, 400)
        self.assertEqual(KitchenPreferences.objects.get().daily_budget, Decimal("125.45"))
        result = self.update(daily_budget=None, max_prep_minutes=None)
        self.assertIsNone(result.data["daily_budget"])
        self.assertEqual(self.signals()["hard"], {"max_cooking_minutes": 1})

    def test_meal_prep(self):
        self.assertEqual(self.create(meal_prep_days=2).status_code, 400)
        self.create(meal_prep_enabled=True, meal_prep_days=7)
        self.assertEqual(self.update(student_mode=True).data["meal_prep_days"], 7)
        for days in (0, 8):
            self.assertEqual(self.update(meal_prep_days=days).status_code, 400)
        self.assertEqual(self.update(meal_prep_enabled=False).data["meal_prep_days"], 1)
        self.assertEqual(self.update(meal_prep_days=3).status_code, 400)

    def signals(self):
        return split_kitchen_preferences(KitchenPreferences.objects.get())

    def test_student_signals_preserve_hard_constraints(self):
        dietary = DietaryPreferences.objects.create(user=self.user, diet_type="vegan")
        dietary.allergies.add("milk")
        original = split_preferences(dietary)
        self.create(available_equipment=["oven"], max_prep_minutes=15, max_cooking_minutes=30,
                    daily_budget="250.99")
        before = self.signals()
        self.assertNotIn("prefer_low_cost", before["soft"])
        self.update(student_mode=True)
        result = self.signals()
        self.assertEqual(result["hard"], before["hard"])
        self.assertEqual(result["hard"], dict(max_prep_minutes=15, max_cooking_minutes=30,
                                              available_equipment=["oven"], currency="TRY",
                                              daily_budget=Decimal("250.99")))
        self.assertTrue(all(result["soft"][key] for key in STUDENT_SIGNALS))
        self.assertFalse(result["soft"]["minimal_cleanup"])
        self.assertFalse(result["soft"]["meal_prep_enabled"])
        self.assertEqual(result["soft"]["cooking_skill"], "beginner")
        self.assertEqual(split_preferences(dietary), original)
        self.update(student_mode=False)
        self.assertEqual(self.signals(), before)

    def test_options(self):
        data = self.client.get(OPTIONS).json()
        self.assertEqual(len(data["equipment"]), 20)
        self.assertIn("air_fryer", data["equipment"])
        self.assertEqual(len(data["meal_types"]), 6)
        self.assertEqual(data["currencies"], ["TRY"])
        self.assertEqual(data["cooking_skills"], ["beginner", "intermediate", "advanced"])
        Equipment.objects.create(code="example")
        self.assertIn("example", self.client.get(OPTIONS).data["equipment"])

    def test_isolation(self):
        self.profile()
        self.put(MEALS)
        self.assertEqual(self.create(user=str(self.other.pk)).status_code, 400)
        self.create()
        self.assertEqual(self.update(user_id=str(self.other.pk)).status_code, 400)
        self.login_as(self.other)
        self.profile()
        self.assertEqual(self.client.get(KITCHEN).status_code, 404)
        self.assertEqual(self.client.get(SCHEDULE).json(), [])
        self.assertEqual(self.put([row | {"user": str(self.user.pk)} for row in MEALS]).status_code, 400)
        self.put(MEALS)
        self.put([])
        self.login_as(self.user)
        self.assertEqual(self.client.get(SCHEDULE).json(), MEALS)

    def test_replace_and_clear(self):
        self.assertEqual(self.put(MEALS).status_code, 400)
        self.profile()
        self.assertEqual(self.put(MEALS[::-1]).json(), MEALS)
        changed = [MEALS[0] | {"scheduled_time": "07:15:00"}, *MEALS[1:]]
        self.assertEqual(self.put(changed).status_code, 200)
        self.assertEqual(self.client.get(SCHEDULE).json(), changed)
        self.assertEqual(self.put([]).json(), [])
        self.assertFalse(MealSchedule.objects.exists())

    def test_invalid_schedule(self):
        self.profile()
        self.put(MEALS)
        for change in (dict(position=1), dict(meal_type="dinner"), dict(meal_type="invalid"),
                       dict(scheduled_time="08:00"), dict(scheduled_time="07:00"),
                       dict(scheduled_time="25:00"), dict(position=0)):
            with self.subTest(change=change):
                self.assertEqual(self.put([MEALS[0], MEALS[1] | change, MEALS[2]]).status_code, 400)
        self.assertEqual(self.put(MEALS[:2]).status_code, 400)
        self.assertEqual(self.client.get(SCHEDULE).json(), MEALS)

    def test_profile_count_change_requires_explicit_clear(self):
        self.profile()
        self.put(MEALS)
        result = self.client.patch(PROFILE, {"meals_per_day": 2}, format="json")
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.client.get(PROFILE).data["meals_per_day"], 3)
        self.assertEqual(self.client.get(SCHEDULE).json(), MEALS)
        self.put([])
        self.assertEqual(self.client.patch(PROFILE, {"meals_per_day": 2}, format="json").status_code, 200)
        self.assertEqual(self.put(MEALS[:2]).status_code, 200)

    def test_six_meals(self):
        self.profile(6)
        meals = [dict(meal_type=meal, position=i, scheduled_time=f"{i + 6:02d}:00")
                 for i, meal in enumerate(self.client.get(OPTIONS).data["meal_types"], 1)]
        self.assertEqual(self.put(meals).status_code, 200)

    def test_schedule_rollback(self):
        self.profile()
        self.put(MEALS)
        with patch.object(MealSchedule.objects, "bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.put(MEALS)
        self.assertEqual(self.client.get(SCHEDULE).json(), MEALS)

    def test_kitchen_rollback(self):
        original = self.create(available_equipment=["oven"]).json()
        manager = type(KitchenPreferences.objects.get().available_equipment)
        with patch.object(manager, "set", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.update(student_mode=True, available_equipment=["grill"])
        self.assertEqual(self.client.get(KITCHEN).json(), original)

    def test_database_constraints(self):
        self.create()
        for field, value in (("meal_prep_days", 2), ("max_prep_minutes", 0),
                             ("max_cooking_minutes", -1), ("daily_budget", 0), ("currency", "USD")):
            with self.subTest(field=field), self.assertRaises(IntegrityError), transaction.atomic():
                KitchenPreferences.objects.update(**{field: value})
