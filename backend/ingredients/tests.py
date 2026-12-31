from decimal import Decimal
from io import BytesIO, StringIO
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from profiles.models import DietaryPreferences, IngredientPreference

from .importer import import_usda
from .models import Ingredient, IngredientCategory, IngredientNutrition
from .nutrients import NUTRIENTS, calculate_ingredient_nutrition
from .usda import MAPPING, amount, map_values

ROOT = "/api/v1/ingredients/"


def archive(extra="", raw="365", energy_unit="KCAL"):
    # Small projection of SR Legacy: two rice states and generic olive oil.
    buffer = BytesIO()
    with ZipFile(buffer, "w") as z:
        z.writestr("sr/food.csv", """fdc_id,data_type,description,food_category_id
168877,sr_legacy_food,"Rice, white, long-grain, regular, raw, enriched",20
168878,sr_legacy_food,"Rice, white, long-grain, regular, enriched, cooked",20
171413,sr_legacy_food,"Oil, olive, salad or cooking",4
""")
        z.writestr("sr/nutrient.csv", f"""id,unit_name
1008,{energy_unit}
1003,G
1062,kJ
1093,MG
""")
        z.writestr("sr/food_nutrient.csv", f"""fdc_id,nutrient_id,amount
168877,1008,{raw}
168877,1003,7.13
168878,1008,130
168878,1003,2.69
168878,1093,1
171413,1008,884
171413,1003,0
""" + extra)
    buffer.seek(0)
    return buffer


class CatalogTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("foods@example.com")
        call_command("seed_ingredients", stdout=StringIO())
        cls.oil = Ingredient.objects.get(slug="olive-oil")

    def setUp(self):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.user)}")

    def test_demo_preferences_and_categories(self):
        self.assertEqual(IngredientCategory.objects.count(), 17)
        self.assertEqual(Ingredient.objects.count(), 20)
        prefs = DietaryPreferences.objects.create(user=self.user, diet_type="vegan")
        links = [(self.oil.pk, "favorite"), (Ingredient.objects.get(slug="apple").pk, "excluded"),
                 (Ingredient.objects.get(slug="milk").pk, "disliked")]
        for pk, kind in links:
            IngredientPreference.objects.create(preferences=prefs, ingredient_id=pk, kind=kind)
        result = import_usda(archive(), batch_size=1)
        self.assertEqual(result["linked"], 1)
        self.assertEqual(Ingredient.objects.count(), 22)
        self.assertEqual(IngredientNutrition.objects.get(source_food_id="171413").ingredient_id, self.oil.pk)
        self.assertCountEqual(prefs.ingredient_choices.values_list("ingredient_id", "kind"), links)
        self.assertEqual(self.client.get(ROOT + "categories/").json()[0]["slug"], "bakery")

    def test_exact_import_keeps_demo_and_unknown_added_sugar(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.zip"
            with ZipFile(archive()) as source, ZipFile(path, "w") as target:
                for key in source.namelist():
                    data = source.read(key).decode()
                    if key.endswith("/food.csv"):
                        data += '173904,sr_legacy_food,"Cereals, oats, regular and quick, not fortified, dry",8\n'
                    elif key.endswith("/nutrient.csv"):
                        data += "2000,G\n1235,G\n"
                    elif key.endswith("/food_nutrient.csv"):
                        data += "173904,1008,379\n173904,2000,0.99\n173904,1003,13.15\n"
                    target.writestr(key, data)
            with self.assertRaises(CommandError):
                call_command("import_usda", "--archive", str(path), "--fdc-id", "9999999")
            for _ in range(2):
                call_command("import_usda", "--archive", str(path), "--fdc-id", "173904", stdout=StringIO())
                call_command("ingredient_translations", "import", stdout=StringIO())
            record = IngredientNutrition.objects.get()
            self.assertEqual(record.source_food_id, "173904")
            self.assertEqual(record.energy_kcal, 379)
            self.assertEqual(record.total_sugars_g, Decimal("0.99"))
            self.assertIsNone(record.added_sugars_g)
            self.assertFalse(Ingredient.objects.filter(slug="oats", nutrition__isnull=False).exists())
            self.assertEqual(record.ingredient.translations.count(), 2)
            for name in ("rolled oats", "kuru yulaf ezmesi"):
                response = self.client.get(ROOT + "autocomplete/", {"q": name})
                self.assertIn(record.ingredient_id, [r["id"] for r in response.json()])

    def test_command_dry_run_and_limit(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.zip"
            path.write_bytes(archive().getvalue())
            out = StringIO()
            call_command("import_usda", "--archive", str(path), "--dry-run", stdout=out)
            self.assertIn("created=3", out.getvalue())
            self.assertFalse(IngredientNutrition.objects.exists())
            self.assertEqual(Ingredient.objects.count(), 20)
            call_command("import_usda", "--archive", str(path), "--limit", "1", stdout=out)
            self.assertEqual(IngredientNutrition.objects.count(), 1)
            with self.assertRaises(CommandError):
                call_command("import_usda", "--archive", str(path), "--limit", "-1")

    def test_refresh_and_uniqueness(self):
        import_usda(archive())
        before = list(IngredientNutrition.objects.order_by("id").values())
        self.assertEqual(import_usda(archive())["unchanged"], 3)
        self.assertEqual(before, list(IngredientNutrition.objects.order_by("id").values()))
        self.assertEqual(import_usda(archive(raw="366"))["updated"], 1)
        record = IngredientNutrition.objects.get(source_food_id="168877")
        self.assertEqual(record.energy_kcal, 366)
        self.assertEqual(IngredientNutrition.objects.count(), 3)
        record.pk = None
        record.ingredient = Ingredient.objects.get(slug="apple")
        with self.assertRaises(IntegrityError), transaction.atomic():
            record.save(force_insert=True)

    def test_reject_invalid_and_rollback(self):
        for data in (archive(raw="NaN"), archive(raw="-1"), archive(raw="Infinity"),
                     archive(energy_unit="kJ"), archive("168878,1008,123\n"), archive("999,1003,1\n")):
            with self.assertRaises(ValueError):
                import_usda(data)
        with patch.object(IngredientNutrition.objects, "bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                import_usda(archive())
        self.assertEqual(Ingredient.objects.count(), 20)
        self.assertFalse(IngredientNutrition.objects.exists())

    def test_units_and_energy(self):
        self.assertEqual(set(MAPPING.values()), set(NUTRIENTS))
        self.assertEqual(amount("0.035", "G", "sodium_mg"), 35)
        self.assertEqual(amount("0.004", "mg", "vitamin_d_ug"), 4)
        self.assertEqual(amount("4", "µg", "iron_mg"), Decimal("0.004"))
        self.assertNotIn("1062", MAPPING)
        self.assertEqual(map_values({"2047": 5, "2048": 4})["energy_kcal"], 4)
        self.assertEqual(map_values({"2048": 4, "1008": 0})["energy_kcal"], 0)
        import_usda(archive())
        record = IngredientNutrition.objects.first()
        for bad in ("NaN", "Infinity", "-0.1"):
            record.fat_g = Decimal(bad)
            with self.assertRaises(ValidationError):
                record.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            IngredientNutrition.objects.filter(pk=record.pk).update(fat_g=-1)

    def test_amounts_and_missing_values(self):
        import_usda(archive())
        food = Ingredient.objects.get(preparation_state="raw")
        result = calculate_ingredient_nutrition(food, "150.25")
        self.assertEqual(len(result), 24)
        self.assertEqual(result["protein_g"], Decimal("10.712825"))
        self.assertIsNone(result["added_sugars_g"])
        self.assertEqual(calculate_ingredient_nutrition(self.oil, 150)["protein_g"], 0)
        for bad in ("-1", "NaN", "Infinity", None):
            with self.assertRaises(ValueError):
                calculate_ingredient_nutrition(food, bad)

    def test_filter_detail_and_query_count(self):
        import_usda(archive())
        self.client.force_authenticate(user=self.user)
        with self.assertNumQueries(2):
            page = self.client.get(ROOT, dict(search="rice", category="grains", has_nutrition="true",
                                              ordering="-name")).json()
        self.assertEqual(page["count"], 2)
        self.assertEqual(set(page["results"][0]), {"id", "slug", "name"})
        unfiltered = self.client.get(ROOT).json()
        self.assertEqual(unfiltered["count"], 22)
        self.assertEqual(len(unfiltered["results"]), 10)
        self.assertEqual(self.client.get(ROOT, {"has_nutrition": "false"}).json()["count"], 19)
        for state, expected in (("raw", "365"), ("cooked", "130")):
            results = self.client.get(ROOT, dict(preparation_state=state)).json()["results"]
            path = ROOT + str(results[0]["id"]) + "/"
            with self.assertNumQueries(1):
                detail = self.client.get(path).json()
            self.assertIsNone(detail["image_url"])
            self.assertEqual(detail["source"]["license"], "CC0-1.0")
            self.assertEqual(Decimal(detail["nutrition_per_100g"]["energy_kcal"]), Decimal(expected))
            with self.assertNumQueries(1):
                scaled = self.client.get(path + "nutrition/?grams=150").json()
            self.assertEqual(Decimal(scaled["nutrients"]["energy_kcal"]), Decimal(expected) * Decimal("1.5"))
            self.assertIsNone(scaled["nutrients"]["added_sugars_g"])

    def test_access_and_invalid_quantities(self):
        path = ROOT + str(self.oil.pk) + "/"
        nutrition = path + "nutrition/"
        self.assertIsNone(self.client.get(path).json()["source"])
        self.assertEqual(self.client.get(nutrition).status_code, 404)
        import_usda(archive())
        self.assertEqual(Decimal(self.client.get(nutrition).json()["nutrients"]["energy_kcal"]), 884)
        for grams in ("", "-1", "NaN", "Infinity", "abc", "1&grams=2"):
            self.assertEqual(self.client.get(nutrition + "?grams=" + grams).status_code, 400)
        self.assertEqual(self.client.get(ROOT + "?preparation_state=bad").status_code, 400)
        Ingredient.objects.filter(pk=self.oil.pk).update(is_active=False)
        for url in (path, nutrition):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.client.credentials()
        for url in (ROOT, path, nutrition, ROOT + "categories/"):
            self.assertEqual(self.client.get(url).status_code, 401)
