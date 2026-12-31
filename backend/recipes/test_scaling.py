from decimal import Decimal, localcontext
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient, IngredientNutrition
from ingredients.usda import SOURCE, VERSION, DATASET
from profiles.models import UserProfile
from .models import Recipe, RecipeIngredient, CookingEvent
from .samples import FOODS
from .scaling import scale_recipe, portions


class ScaleTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("scale@example.com")
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.user)))
        self.recipe = Recipe.objects.create(name_en="Test", name_tr="Deneme", prep_minutes=5, cook_minutes=10,
                                            default_servings=4, creator=self.user, difficulty="beginner")
        self.url = f"/api/v1/recipes/{self.recipe.pk}/scale/"
        self.food = Ingredient.objects.create(name="Test", slug="test")
        self.recipe.steps.create(position=1, instruction_en="Bake", instruction_tr="Pişir",
                                 temperature_c=180, duration_minutes=10)

    def line(self, qty, unit, **kwargs):
        return self.recipe.ingredients.create(ingredient=self.food, quantity=Decimal(qty), unit=unit,
                                              position=self.recipe.ingredients.count() + 1, **kwargs)

    def test_examples(self):
        self.line(300, "g")
        self.line(3, "piece", optional=True, group="sauce")
        self.line(500, "ml")
        self.line(1, "cup")
        self.line(1, "kg")
        self.line(3000, "g")
        before = list(RecipeIngredient.objects.values())
        def rows(n):
            return scale_recipe(self.recipe, n)["ingredients"]

        self.assertEqual(rows(2)[0]["scaled_grams"], "150")
        self.assertEqual(rows(6)[0]["scaled_grams"], "450")
        half = rows(2)
        self.assertEqual(half[1]["scaled_quantity"], "1.5")
        self.assertEqual(half[1]["display_quantity"], "1½")
        self.assertTrue(half[1]["optional"])
        self.assertEqual(half[1]["group"], "sauce")
        self.assertEqual(half[5]["display_quantity"], "1.5")
        self.assertEqual(half[5]["display_unit"], "kg")
        self.assertEqual(rows(1)[4]["scaled_grams"], "250")
        self.recipe.default_servings = 2
        result = scale_recipe(self.recipe, 4)
        milk, cup = result["ingredients"][2:4]
        self.assertEqual((milk["display_quantity"], milk["display_unit"]), ("1", "L"))
        self.assertEqual(cup["scaled_quantity"], "2")
        self.assertIsNone(cup["scaled_grams"])
        self.assertFalse(result["conversion_complete"])
        self.assertIsNone(result["total_grams"])
        self.assertIsNone(result["grams_per_serving"])
        self.assertEqual(result["missing_grams"], [2, 3, 4])
        self.assertEqual(result["total_minutes"], 15)
        self.assertEqual(result["steps"][0]["temperature_c"], 180)
        self.assertEqual(result["steps"][0]["duration_minutes"], 10)
        self.assertEqual(before, list(RecipeIngredient.objects.values()))
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.default_servings, 4)
        self.assertFalse(CookingEvent.objects.exists())

    def test_decimal(self):
        self.recipe.default_servings = 3
        self.line("0.000001", "mg")
        self.line(3, "piece", grams=150)
        result = scale_recipe(self.recipe, 1)
        self.assertEqual(result["ingredients"][1]["scaled_grams"], "50")
        self.assertEqual(result["total_grams"], result["grams_per_serving"])
        self.assertTrue(result["total_grams"].startswith("50.00000000033333333"))
        self.assertEqual(scale_recipe(self.recipe, 3)["total_grams"], "150.000000001")
        for n in (-1, 0, 21, True, 2.5, "4"):
            with self.assertRaises(ValueError):
                scale_recipe(self.recipe, n)

    def test_usda(self):
        record = IngredientNutrition.objects.create(ingredient=self.food, source_name=SOURCE,
                    source_food_id="171413", dataset_type=DATASET, dataset_version=VERSION)
        self.line(1, "tbsp")
        self.line(1, "tbsp", grams=12)
        self.line(1, "ml")
        self.assertEqual(len(portions()), 373)
        items = scale_recipe(self.recipe)["ingredients"]
        self.assertEqual(items[0]["scaled_grams"], "13.5")
        self.assertEqual(items[1]["scaled_grams"], "12")
        self.assertIsNone(items[2]["scaled_grams"])
        self.assertIsNone(scale_recipe(self.recipe, unit_system="tr")["ingredients"][0]["scaled_grams"])
        for key, unit, expected in (("169230", "clove", "3"), ("172688", "slice", "32"),
                                    ("174158", "L", "1000"), ("172217", "cup", "244"),
                                    ("171287", "piece", None)):
            record.source_food_id = key
            record.save()
            self.recipe.ingredients.filter(position=1).update(unit=unit)
            self.assertEqual(scale_recipe(self.recipe)["ingredients"][0]["scaled_grams"], expected)
        record.dataset_version = "other"
        record.save()
        self.assertIsNone(scale_recipe(self.recipe)["ingredients"][2]["scaled_grams"])

    def test_labels(self):
        for unit in ("tsp", "tbsp", "dessert_tsp", "tea_glass", "water_glass", "cup", "cl", "pinch", "piece"):
            self.line(1, unit)
        tr = self.client.get(self.url + "?unit_system=tr&language=en&servings=2").json()["ingredients"]
        self.assertEqual([i["volume_ml"] for i in tr[:7]], ["1.25", "5", "2.5", "50", "100", "120", "5"])
        self.assertEqual(tr[-1]["display_quantity"], "½")
        us = self.client.get(self.url + "?unit_system=us&lang=tr&servings=1").json()["ingredients"]
        self.assertEqual(us[0]["volume_ml"], "1.25")
        self.assertEqual(us[-1]["display_unit"], "adet")
        self.assertEqual(us[-1]["display_quantity"], "¼")
        self.assertEqual(scale_recipe(self.recipe, unit_system="metric")["ingredients"][5]["volume_ml"], "250")

    def test_priority_security_and_errors(self):
        self.line(5, "g")
        self.assertEqual(self.client.get(self.url).data["servings_source"], "recipe")
        UserProfile.objects.create(user=self.user, birth_date="1999-01-01", height_cm=178, current_weight_kg=76,
                                   sex="male", activity_level="light", goal="maintain", default_servings=5)
        self.assertEqual(self.client.get(self.url).data["target_servings"], 5)
        self.assertEqual(self.client.get(self.url + "?servings=20").data["target_servings"], 20)
        for param in ("servings=", "servings=0", "servings=21", "servings=2.5", "servings=1&servings=2",
                      "servings=NaN", "servings=" + "9"*500, "unit_system=bad", "language=bad"):
            self.assertEqual(self.client.get(self.url + "?" + param).status_code, 400)
        self.assertEqual(self.client_class().get(self.url).status_code, 401)
        self.client.force_authenticate(get_user_model().objects.create_user("other@example.com"))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        Recipe.objects.filter(pk=self.recipe.pk).update(is_active=False)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_specific_portion_evidence(self):
        record = IngredientNutrition.objects.create(
            ingredient=self.food, source_name=SOURCE, source_food_id="171287",
            dataset_type=DATASET, dataset_version=VERSION)
        self.line(4, "large_egg")
        self.line(4, "piece")
        self.line(400, "ml")
        self.line(300, "ml")
        eggs, unknown, *volumes = scale_recipe(self.recipe, 3)["ingredients"]
        self.assertEqual(eggs["scaled_grams"], "150")
        self.assertEqual(eggs["conversion_source"]["portion_id"], "88374")
        self.assertIsNone(unknown["scaled_grams"])
        self.assertTrue(all(row["scaled_grams"] is None for row in volumes))
        record.source_food_id = "172217"
        record.save()
        for system in ("us", "metric", "tr"):
            result = scale_recipe(self.recipe, 4, unit_system=system)
            for item, ml in zip(result["ingredients"][2:], (400, 300)):
                self.assertEqual(item["conversion_source"]["portion_id"], "90103")
                self.assertLess(abs(Decimal(item["scaled_grams"]) * Decimal("29.5735") -
                                    ml * Decimal("30.5")), Decimal("1e-42"))
        record.source_food_id = "171284"
        record.save()
        self.assertIsNone(scale_recipe(self.recipe)["ingredients"][2]["scaled_grams"])

    def test_seed_and_queries(self):
        for key, ref in FOODS.items():
            food = Ingredient.objects.create(name=key, slug=f"usda-{ref}")
            if isinstance(ref, int):
                IngredientNutrition.objects.create(ingredient=food, source_food_id=str(ref), source_name=SOURCE,
                                                    dataset_type=DATASET, dataset_version=VERSION)
        call_command("seed_recipes", stdout=StringIO())
        dry = Ingredient.objects.get(nutrition__source_food_id="173904")
        demo = Ingredient.objects.create(slug="oats", name="Oats")
        self.line(100, "g", grams=100)
        self.recipe.ingredients.update(ingredient=demo)
        rows = RecipeIngredient.objects.filter(recipe__is_system=True, ingredient=dry)
        ids = set(rows.values_list("pk", flat=True))
        self.assertEqual(len(ids), 2)
        rows.update(ingredient=demo)
        call_command("seed_recipes", stdout=StringIO())
        self.assertSetEqual(set(rows.values_list("pk", flat=True)), ids)
        self.assertEqual(self.recipe.ingredients.get().ingredient_id, demo.pk)
        saved = list(RecipeIngredient.objects.order_by("pk").values())
        call_command("seed_recipes", stdout=StringIO())
        self.assertEqual(saved, list(RecipeIngredient.objects.order_by("pk").values()))
        self.client.force_authenticate(self.user)
        self.assertEqual(Recipe.objects.filter(is_system=True).count(), 20)
        for recipe in Recipe.objects.filter(is_system=True):
            with self.assertNumQueries(4):
                response = self.client.get(f"/api/v1/recipes/{recipe.pk}/scale/?servings=4")
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.data["ingredients"])
                self.assertTrue(response.data["conversion_complete"], recipe.name_en)
                with localcontext() as ctx:
                    ctx.prec = 60
                    difference = Decimal(response.data["total_grams"]) - Decimal(response.data["grams_per_serving"]) * 4
                    self.assertLess(abs(difference), Decimal("1e-42"))
        self.assertEqual(CookingEvent.objects.count(), 0)
