from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import NutritionSettings, ScientificReference
from .services.macros import calculate_macros, nutrient_fields
from .services.targets import calorie_target
from .tests import ENERGY, PROFILE, ROOT, SETTINGS

TARGETS = ROOT + "targets/"
MACROS = ROOT + "macros/"
PRESETS = ROOT + "macro-presets/"
DIET = PROFILE + "dietary/"
GRAMS = dict(protein_grams=150, carbohydrate_grams=250, fat_grams=80)
PERCENT = dict(protein_percentage=20, carbohydrate_percentage=50, fat_percentage=30)


class FormulaTests(SimpleTestCase):
    def test_a_goals(self):
        for goal, expected in (("lose_weight", 2250), ("maintain", 2500),
                               ("gain_weight", 2750), ("build_muscle", 2625)):
            self.assertEqual(calorie_target(2500, goal), expected)

    def test_b_c_and_other_presets(self):
        for preset, protein, carbs, fat_energy in (
            ("balanced", 120, 300, 720), ("high_protein", 180, 270, 600),
            ("low_fat", 150, 330, 480), ("high_carb", 120, 360, 480),
        ):
            result = calculate_macros(2400, preset=preset)
            self.assertEqual(result["protein_grams"], protein)
            self.assertEqual(result["carbohydrate_grams"], carbs)
            self.assertEqual(result["fat_grams"], Decimal(fat_energy) / 9)
            self.assertEqual(result["reconstructed_energy_kcal"], 2400)
            self.assertEqual(result["warnings"], [])

    def test_d_manual_and_tolerance(self):
        for target in ("2320", "2320.10", "2319.90"):
            result = calculate_macros(target, grams=(150, 250, 80))
            self.assertEqual(result["reconstructed_energy_kcal"], 2320)
            self.assertEqual(result["energy_difference_kcal"], 2320 - Decimal(target))
        with self.assertRaises(ValueError):
            calculate_macros("2320.11", grams=(150, 250, 80))

    def test_precision_and_safety(self):
        self.assertEqual(calorie_target("2547.1875", "build_muscle"), Decimal("2674.546875"))
        for value in (0, -5, "NaN", "Infinity", "1200", 9999):
            with self.assertRaises(ValueError):
                calorie_target(2500, "maintain", "manual", value)
        with self.assertRaises(ValueError):
            calorie_target(1300, "lose_weight")


class TargetTests(APITestCase):
    def setUp(self):
        clock = patch("profiles.models.timezone.localdate", return_value=date(2026, 6, 15))
        clock.start()
        self.addCleanup(clock.stop)
        self.user = get_user_model().objects.create_user("targets@example.com")
        self.login_as(self.user)
        self.profile()

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def profile(self):
        body = dict(birth_date="2003-06-15", sex="male", height_cm=178, current_weight_kg=85,
                    activity_level="light", goal="maintain")
        self.assertEqual(self.client.post(PROFILE, body, format="json").status_code, 201)

    def change(self, **data):
        self.assertEqual(self.client.patch(PROFILE, data, format="json").status_code, 200)

    def settings(self, status=200, **data):
        result = self.client.patch(SETTINGS, data, format="json")
        self.assertEqual(result.status_code, status, result.data)
        return result.json()

    def get(self, path=MACROS, status=200):
        result = self.client.get(path)
        self.assertEqual(result.status_code, status, result.data)
        return result.json()

    def test_automatic_recalculation(self):
        original = self.get()
        self.assertEqual(original["target_calories"], 3079.68)
        self.assertEqual(original["macro_preset"], "balanced")
        self.change(default_servings=6, meals_per_day=5)
        self.assertEqual(original, self.get())
        self.change(goal="build_muscle")
        self.assertEqual(self.get()["macro_preset"], "high_protein")
        self.assertEqual(self.get()["target_calories"], 3233.664)
        self.change(current_weight_kg=86)
        self.assertEqual(self.get(TARGETS)["target_calories"], 3249.351)
        self.assertFalse(NutritionSettings.objects.exists())

    def test_manual_patch_and_display(self):
        self.settings(calorie_mode="manual", manual_calories="2400.00",
                      macro_mode="preset", macro_preset="high_protein")
        self.change(current_weight_kg=79)
        saved = self.settings(preferred_energy_method="mifflin_activity")
        self.assertEqual(saved["manual_calories"], "2400.00")
        self.assertEqual(saved["macro_preset"], "high_protein")
        result = self.get()
        self.assertEqual(result["target_calories"], 2400)
        self.assertEqual(result["fat_grams"], 66.67)
        self.assertEqual(result["energy_method"], "mifflin_activity")
        self.assertEqual(result["reconstructed_energy_kcal"], 2400)
        self.assertEqual(result["energy_difference_kcal"], 0)
        self.assertEqual(self.get(ENERGY)["selected_energy_kcal"], 2464.6875)

    def test_percentages_and_amdr(self):
        self.settings(macro_mode="custom_percentage", **PERCENT)
        self.settings(protein_percentage=40, carbohydrate_percentage=30)
        result = self.get()
        self.assertEqual(result["fat_percentage"], 30)
        self.assertEqual(len([w for w in result["warnings"] if "AMDR" in w]), 2)
        self.settings(protein_percentage=0, carbohydrate_percentage=70)
        self.assertEqual(self.get()["protein_grams"], 0)

    def test_bad_percentages(self):
        self.settings(400, macro_mode="custom_percentage", protein_percentage=30)
        for value in ("19.99", "20.01", "-1", 101, "NaN", None):
            self.settings(400, macro_mode="custom_percentage", **(PERCENT | {"protein_percentage": value}))
        self.assertFalse(NutritionSettings.objects.exists())

    def test_invalid_modes_and_amounts(self):
        for value in (None, -1, 0, "Infinity", "NaN", 1000, 6001, "2400.555"):
            self.settings(400, calorie_mode="manual", manual_calories=value)
        for value in (0, -1, "NaN", 9000, None):
            self.settings(400, macro_mode="custom_grams", **(GRAMS | {"protein_grams": value}))
        self.settings(400, macro_mode="preset")
        self.settings(400, macro_mode="preset", macro_preset="unknown")
        self.settings(400, calorie_mode="invalid")
        self.settings(400, macro_mode="invalid")

    def test_grams_atomic_patch(self):
        self.settings(calorie_mode="manual", manual_calories=2320, macro_mode="custom_grams", **GRAMS)
        self.assertEqual(self.get()["reconstructed_energy_kcal"], 2320)
        self.settings(400, manual_calories=2400)
        self.assertEqual(self.get(TARGETS)["target_calories"], 2320)
        self.settings(manual_calories=2400, protein_grams=170)
        self.assertEqual(self.get()["carbohydrate_grams"], 250)

    def test_stale_grams_preserved(self):
        self.settings(macro_mode="custom_grams", protein_grams=150, carbohydrate_grams=394.92, fat_grams=100)
        self.change(current_weight_kg=90)
        self.assertIn("Revise", self.get(MACROS, 400)["detail"])
        self.assertEqual(self.get(SETTINGS)["carbohydrate_grams"], "394.92")
        self.settings(macro_mode="automatic")
        self.assertEqual(self.get()["macro_preset"], "balanced")

    def test_unsupported_and_goal_conflict(self):
        self.change(goal="lose_weight", target_weight_kg=90)
        self.assertIn("conflicts", self.get(TARGETS, 400)["detail"])
        self.change(target_weight_kg=45)
        self.get(TARGETS, 400)
        self.change(target_weight_kg=None, birth_date="1940-01-01")
        self.get(TARGETS, 400)
        self.change(birth_date="2010-01-01")
        self.get(MACROS, 400)
        self.change(birth_date="1990-01-01", sex="unspecified")
        self.get(TARGETS, 400)

    def test_dietary_integration(self):
        body = dict(diet_type="vegetarian", allergies=["milk"], intolerances=["gluten"],
                    religious_restrictions=["halal"],
                    special_diets=[{"code": "ketogenic", "mode": "strict"}])
        self.assertEqual(self.client.post(DIET, body, format="json").status_code, 201)
        self.assertIn("ketogenic", self.get(MACROS, 400)["detail"])
        self.assertEqual(self.get(TARGETS)["target_calories"], 3079.68)
        for mode in ("preferred", "strict"):
            result = self.client.patch(DIET, {"special_diets": [{"code": "high_protein", "mode": mode}]},
                                       format="json")
            self.assertEqual(result.status_code, 200)
            if mode == "preferred":
                self.assertTrue(any("high_protein" in w for w in self.get()["warnings"]))
            else:
                self.get(MACROS, 400)
        self.settings(macro_mode="preset", macro_preset="high_protein")
        self.assertEqual(self.get()["protein_percentage"], 30)

    def test_isolation_and_missing(self):
        self.settings(calorie_mode="manual", manual_calories=2400)
        self.login_as(get_user_model().objects.create_user("second@example.com"))
        self.get(TARGETS, 404)
        self.get(MACROS, 404)
        self.settings(400, user=str(self.user.pk), calorie_mode="automatic")
        self.profile()
        self.assertEqual(self.get()["target_calories"], 3079.68)

    def test_auth_and_public_presets(self):
        self.client.credentials()
        for path in (TARGETS, MACROS, SETTINGS):
            self.get(path, 401)
        self.assertEqual(len(self.get(PRESETS)["presets"]), 4)
        self.assertEqual(self.client.post(PRESETS, {}).status_code, 405)

    def test_reference_links_and_explanations(self):
        slugs = set(ScientificReference.objects.values_list("slug", flat=True))
        self.assertTrue({"nice-ng246", "nhs-weight-gain", "slater-2019", "health-canada-amdr",
                         "health-canada-macronutrients", "usda-fnic"} <= slugs)
        for path in (TARGETS, MACROS):
            result = self.get(path)
            for refs in result["reference_slugs"].values():
                self.assertTrue(set(refs) <= slugs)
            for key in ("formula_version", "assumptions", "limitations", "warnings", "calculation_steps"):
                self.assertTrue(result[key])
