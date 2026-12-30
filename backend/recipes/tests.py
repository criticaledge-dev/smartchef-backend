from copy import deepcopy
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient, IngredientNutrition, IngredientTranslation
from ingredients.usda import SOURCE

from .models import Recipe, RecipeIngredient, RecipeStep
from .samples import FOODS, RECIPES

ROOT = "/api/v1/recipes/"


class RecipeTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("cook@example.com")
        cls.other = get_user_model().objects.create_user("second@example.com")
        cls.raw = Ingredient.objects.create(name="Rice, raw", slug="rice-raw", preparation_state="raw")
        cls.cooked = Ingredient.objects.create(name="Rice, cooked", slug="rice-cooked", preparation_state="cooked")
        IngredientTranslation.objects.create(ingredient=cls.cooked, language_code="tr", display_name="Pişmiş pirinç")
        cls.data = dict(
            name_en="Rice bowl", name_tr="Pirinç kasesi", description_en="Quick", description_tr="Hızlı",
            prep_minutes=5, cook_minutes=0, difficulty="beginner", default_servings=2,
            equipment=["frying_pan"], cuisine="turkish", categories=["bowl"], tags=["quick"],
            meal_types=["lunch"], ingredients=[
                dict(position=2, ingredient_id=cls.cooked.pk, quantity="130.25", unit="g"),
                dict(position=1, ingredient_id=cls.raw.pk, quantity="1", unit="cup", optional=True),
            ], steps=[
                dict(position=2, instruction_tr="Servis edin", instruction_en="Serve", ingredient_positions=[2]),
                dict(position=1, instruction_tr="Hazırlayın", instruction_en="Prepare", ingredient_positions=[1, 2]),
            ],
        )

    def setUp(self):
        self.login_as(self.owner)

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def create(self):
        response = self.client.post(ROOT, self.data, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return ROOT + response.data["id"] + "/"

    def test_create_localize_update_delete(self):
        path = self.create()
        data = self.client.get(path, HTTP_ACCEPT_LANGUAGE="tr-TR").json()
        self.assertEqual(data["name"], self.data["name_tr"])
        self.assertEqual(data["description"], "Hızlı")
        self.assertEqual(data["total_minutes"], 5)
        self.assertEqual(data["steps"][0]["instruction"], "Hazırlayın")
        self.assertEqual(data["steps"][0]["ingredient_positions"], [1, 2])
        self.assertEqual(data["ingredients"][1]["name"], "Pişmiş pirinç")
        self.assertIsNone(data["ingredients"][0]["grams"])
        self.assertEqual(data["ingredients"][1]["grams"], "130.250000")
        self.assertEqual([r["preparation_state"] for r in data["ingredients"]], ["raw", "cooked"])
        self.assertEqual(self.client.get(path + "?lang=en-US", HTTP_ACCEPT_LANGUAGE="tr").data["name"], "Rice bowl")
        self.assertEqual(self.client.get(ROOT + "mine/").data["count"], 1)
        lines = deepcopy(self.data["ingredients"])
        lines[0]["quantity"] = "150"
        changed = self.client.patch(path + "?lang=tr", dict(ingredients=lines, equipment=[]), format="json")
        self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(changed.data["steps"], data["steps"])
        self.assertEqual(changed.data["equipment"], [])
        self.assertEqual(changed.data["ingredients"][1]["grams"], "150.000000")
        lines.pop()
        self.assertEqual(self.client.patch(path, dict(ingredients=lines), format="json").status_code, 400)
        replacement = dict(ingredients=lines, steps=[self.data["steps"][0]], cook_minutes=4)
        changed = self.client.patch(path, replacement, format="json")
        self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(changed.data["total_minutes"], 9)
        self.assertEqual(len(changed.data["steps"]), 1)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertFalse(Recipe.objects.get().is_active)

    def test_private_and_system(self):
        path = self.create()
        self.login_as(self.other)
        for url in (ROOT, ROOT + "mine/"):
            self.assertEqual(self.client.get(url).data["count"], 0)
        for method in ("get", "patch", "delete"):
            self.assertEqual(getattr(self.client, method)(path).status_code, 404)
        Recipe.objects.update(is_system=True, creator=None)
        self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get(ROOT + "mine/").data["count"], 0)
        for method in ("patch", "delete"):
            self.assertEqual(getattr(self.client, method)(path).status_code, 403)
        self.assertEqual(self.client.post(ROOT + "mine/", {}, format="json").status_code, 405)

    def test_jwt(self):
        path = self.create()
        self.client.credentials()
        for method, url in (("get", ROOT), ("get", ROOT + "mine/"), ("get", path),
                            ("post", ROOT), ("patch", path), ("delete", path)):
            self.assertEqual(getattr(self.client, method)(url).status_code, 401)

    def test_validation(self):
        for field, value in (("creator", str(self.other.pk)), ("is_system", True), ("is_active", False),
                             ("default_servings", 0), ("prep_minutes", -1), ("cook_minutes", -1),
                             ("prep_minutes", 0), ("difficulty", "bad"), ("equipment", ["bad"]),
                             ("steps", []), ("ingredients", []), ("meal_types", ["other"]),
                             ("tags", ["tag", "tag"]), ("source_url", "bad")):
            response = self.client.post(ROOT, {**self.data, field: value}, format="json")
            self.assertEqual(response.status_code, 400, field)
        self.assertFalse(Recipe.objects.exists())
        path = self.create()
        hidden = Ingredient.objects.create(name="Hidden", slug="hidden", is_active=False)
        for key, invalid in (
            ("ingredients", [dict(quantity=v) for v in ("NaN", "Infinity", 0, -1, "0.0000001")] +
             [dict(grams=-1), dict(grams=3), dict(unit="bad"), dict(ingredient_id=hidden.pk), dict(position=1)]),
            ("steps", [dict(position=1), dict(ingredient_positions=[99]), dict(ingredient_positions=[1, 1]),
                       dict(duration_minutes=0), dict(duration_minutes=-1), dict(temperature_c="-274")]),
        ):
            for changes in invalid:
                rows = deepcopy(self.data[key])
                rows[0].update(changes)
                result = self.client.patch(path, {key: rows}, format="json")
                self.assertEqual(result.status_code, 400, changes)
            self.assertEqual(self.client.patch(path, {key: [{}]}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"creator": str(self.other.pk)}, format="json").status_code, 400)

    def test_atomic_write(self):
        path = self.create()
        before = self.client.get(path).json()
        with patch.object(RecipeStep.ingredients.through.objects, "bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.client.patch(path, dict(self.data, name_en="Changed", equipment=[]), format="json")
        self.assertEqual(self.client.get(path).json(), before)

    def test_model_validation(self):
        self.create()
        row = RecipeIngredient.objects.first()
        row.quantity = -1
        with self.assertRaises(ValidationError):
            row.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Recipe.objects.update(default_servings=0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Recipe.objects.update(is_system=True)

    def test_seed_and_queries(self):
        with self.assertRaises(CommandError):
            call_command("seed_recipes", stdout=StringIO())
        for key, ref in FOODS.items():
            food = Ingredient.objects.create(name=key, slug=key)
            if isinstance(ref, int):
                IngredientNutrition.objects.create(ingredient=food, source_food_id=str(ref), source_name=SOURCE)
        call_command("seed_recipes", stdout=StringIO())
        before = list(Recipe.objects.values_list("pk", "updated_at"))
        call_command("seed_recipes", stdout=StringIO())
        self.assertEqual(before, list(Recipe.objects.values_list("pk", "updated_at")))
        self.assertEqual(len(before), len(RECIPES))
        self.assertGreaterEqual(len(before), 20)
        self.client.force_authenticate(self.owner)
        with self.assertNumQueries(3):
            page = self.client.get(ROOT).json()
        self.assertEqual(len(page["results"]), 10)
        self.assertTrue(page["next"])
        result = self.client.get(ROOT, {"search": "Pepper Tofu"}).json()
        item = result["results"][0]
        self.assertNotIn("steps", item)
        with self.assertNumQueries(6):
            detail = self.client.get(ROOT + item["id"] + "/?lang=tr").json()
        self.assertEqual(detail["name"], "Biberli Tofu")
        self.assertEqual(len(detail["steps"]), 3)
