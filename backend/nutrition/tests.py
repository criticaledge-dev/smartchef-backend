from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import NutritionSettings, ScientificReference
from .services.energy import calculate_energy

ROOT = "/api/v1/nutrition/"
ENERGY = ROOT + "energy/"
SETTINGS = ROOT + "settings/"
PROFILE = "/api/v1/profile/"


class EquationTests(SimpleTestCase):
    def estimate(self, **changes):
        example = dict(age=23, sex="male", height_cm=178, weight_kg=85, activity_level="light")
        return calculate_energy(**(example | changes))

    def test_reference_case(self):
        result = self.estimate()
        self.assertEqual(result["resting_energy_kcal"], Decimal("1852.5"))
        self.assertEqual(result["activity_tdee_kcal"], Decimal("2547.1875"))
        self.assertEqual(result["dri_eer_kcal"], Decimal("3079.68"))
        self.assertEqual(result["difference_kcal"], Decimal("532.4925"))
        self.assertEqual(result["selected_energy_kcal"], Decimal("3079.68"))

    def test_female_ree(self):
        self.assertEqual(self.estimate(sex="female")["resting_energy_kcal"], Decimal("1686.5"))

    def test_dri_categories(self):
        # Independent fixtures in hundredths of kcal for 23 years, 178 cm, 85 kg.
        expected = [
            ("sedentary", "inactive", 285948, 243718),
            ("light", "low_active", 307968, 262124),
            ("moderate", "active", 326864, 276204),
            ("active", "active", 326864, 276204),
            ("very_active", "very_active", 363596, 303266),
        ]
        for level, category, male, female in expected:
            for sex, hundredths in (("male", male), ("female", female)):
                with self.subTest(level=level, sex=sex):
                    result = self.estimate(activity_level=level, sex=sex)
                    self.assertEqual(result["activity_category"], category)
                    self.assertEqual(result["dri_eer_kcal"] * 100, hundredths)

    def test_activity_multipliers(self):
        for level, value in (("sedentary", "2223"), ("light", "2547.1875"),
                             ("moderate", "2871.375"), ("active", "3195.5625"),
                             ("very_active", "3519.75")):
            self.assertEqual(self.estimate(activity_level=level)["activity_tdee_kcal"], Decimal(value))

    def test_no_early_rounding(self):
        result = self.estimate(weight_kg="85.37", height_cm="178.13")
        self.assertEqual(result["activity_tdee_kcal"], Decimal("2553.3921875"))

    def test_scope(self):
        self.assertGreater(self.estimate(age=19)["selected_energy_kcal"], 0)
        for changes in ({"age": 18}, {"age": 121}, {"sex": "unspecified"}, {"method": "other"},
                        {"activity_level": "invalid"}, {"height_cm": 0}, {"weight_kg": -1},
                        {"weight_kg": 0}, {"height_cm": -2}, {"height_cm": 350},
                        {"weight_kg": "NaN"}, {"weight_kg": 999}, {"weight_kg": 25, "height_cm": 220}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.estimate(**changes)


class NutritionAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("energy@example.com")
        cls.other = get_user_model().objects.create_user("other@example.com")

    def setUp(self):
        clock = patch("profiles.models.timezone.localdate", return_value=date(2026, 6, 15))
        clock.start()
        self.addCleanup(clock.stop)
        self.login_as(self.user)

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def profile(self, **changes):
        values = dict(birth_date="2003-06-15", sex="male", height_cm=178, current_weight_kg=85,
                      activity_level="light", goal="maintain")
        self.assertEqual(self.client.post(PROFILE, values | changes, format="json").status_code, 201)

    def energy(self):
        response = self.client.get(ENERGY)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_get_defaults_without_writes(self):
        self.assertEqual(self.client.get(SETTINGS).json(), {"preferred_energy_method": "dri_2023"})
        self.assertEqual(self.client.get(ENERGY).status_code, 404)
        self.profile()
        self.assertEqual(self.energy()["selected_method"], "dri_2023")
        self.assertEqual(self.energy()["selected_energy_kcal"], 3079.68)
        self.assertFalse(NutritionSettings.objects.exists())

    def test_switch_and_isolation(self):
        self.profile()
        self.assertEqual(self.client.patch(SETTINGS, {"preferred_energy_method": "mifflin_activity"},
                                           format="json").status_code, 200)
        self.assertEqual(self.energy()["selected_energy_kcal"], 2547.1875)
        self.login_as(self.other)
        self.assertEqual(self.client.get(ENERGY, {"user": self.user.pk}).status_code, 404)
        self.profile(sex="female")
        self.assertEqual(self.energy()["selected_energy_kcal"], 2621.24)
        self.assertEqual(NutritionSettings.objects.count(), 1)

    def test_invalid_settings(self):
        for data in ({"preferred_energy_method": "unknown"},
                     {"user": str(self.other.pk), "preferred_energy_method": "dri_2023"}):
            self.assertEqual(self.client.patch(SETTINGS, data, format="json").status_code, 400)
        self.assertFalse(NutritionSettings.objects.exists())

    def test_live_profile(self):
        self.profile()
        for changes, expected in (({"default_servings": 10}, 3079.68), ({"meals_per_day": 6}, 3079.68),
                                  ({"current_weight_kg": 86}, 3094.62), ({"activity_level": "active"}, 3284.55)):
            self.assertEqual(self.client.patch(PROFILE, changes, format="json").status_code, 200)
            self.assertEqual(self.energy()["selected_energy_kcal"], expected)

    def test_eligibility(self):
        self.profile(birth_date="2007-06-16")
        self.assertEqual(self.client.get(ENERGY).status_code, 400)
        for change, status in (({"birth_date": "2007-06-15"}, 200), ({"sex": "unspecified"}, 400),
                               ({"sex": "male", "height_cm": 2}, 400)):
            self.assertEqual(self.client.patch(PROFILE, change, format="json").status_code, 200)
            self.assertEqual(self.client.get(ENERGY).status_code, status)

    def test_authentication(self):
        self.client.credentials()
        for response in (self.client.get(ENERGY), self.client.get(SETTINGS), self.client.patch(SETTINGS, {})):
            self.assertEqual(response.status_code, 401)

    def test_public_references_and_methods(self):
        self.client.credentials()
        refs = self.client.get(ROOT + "references/").json()
        self.assertEqual({r["slug"] for r in refs}, {"mifflin-1990", "dri-2023", "health-canada-eer"})
        for ref in refs:
            url = ROOT + "references/" + ref["slug"] + "/"
            self.assertEqual(self.client.get(url).json(), ref)
            self.assertEqual(self.client.patch(url, {}).status_code, 405)
        self.assertEqual(self.client.get(ROOT + "methods/").json()["default"], "dri_2023")

    def test_explanations(self):
        self.profile()
        result = self.energy()
        self.assertEqual(result["reference_slugs"]["activity_tdee_kcal"], ["mifflin-1990"])
        self.assertEqual(result["reference_slugs"]["dri_eer_kcal"], ["dri-2023", "health-canada-eer"])
        for slugs in result["reference_slugs"].values():
            self.assertEqual(ScientificReference.objects.filter(slug__in=slugs).count(), len(slugs))
        self.assertEqual(result["calculation_inputs"]["age_years"], 23)
        self.assertEqual(result["calculation_steps"]["activity_tdee_kcal"]["factors"], [1852.5, 1.375])
        self.assertIn("14.94W", result["formula"]["dri_eer_kcal"])
        self.assertIn("pregnancy", result["warnings"][0])
        for field in ("assumptions", "limitations", "formula_version"):
            self.assertTrue(result[field])
