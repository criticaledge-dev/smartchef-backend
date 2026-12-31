from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient

from .dietary import split_preferences
from .models import Allergy, DietaryPreferences, IngredientPreference

ROOT = "/api/v1/profile/dietary/"
OPTIONS = ROOT + "options/"
INGREDIENTS = "/api/v1/ingredients/"


class DietaryTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("food@example.com")
        cls.other = get_user_model().objects.create_user("other@example.com")
        call_command("seed_ingredients", stdout=StringIO())
        cls.apple = Ingredient.objects.get(slug="apple").pk
        cls.onion = Ingredient.objects.get(slug="onion").pk
        cls.milk = Ingredient.objects.get(slug="milk").pk
        cls.hidden = Ingredient.objects.create(name="Rice test", slug="rice-test", is_active=False)
        cls.body = {
            "diet_type": "vegetarian",
            "special_diets": [{"code": "low_carb", "mode": "preferred"},
                              {"code": "dairy_free", "mode": "strict"}],
            "allergies": ["milk", "peanuts"],
            "intolerances": ["lactose", "fructose"],
            "religious_restrictions": ["no_pork", "no_alcohol"],
            "favorite_cuisines": ["turkish", "italian"],
            "excluded_ingredients": [cls.milk],
            "disliked_ingredients": [cls.onion],
            "favorite_ingredients": [cls.apple],
        }

    def setUp(self):
        self.login_as(self.user)

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def create(self, **changes):
        return self.client.post(ROOT, self.body | changes, format="json")

    def update(self, **changes):
        return self.client.patch(ROOT, changes, format="json")

    def test_create_get_multiple(self):
        result = self.create()
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.json(), self.client.get(ROOT).json())
        self.assertEqual(result.data["diet_type"], "vegetarian")
        for key, value in self.body.items():
            if isinstance(value, list):
                self.assertCountEqual(result.data[key], value)

    def test_missing_and_duplicate(self):
        self.assertEqual(self.client.get(ROOT).status_code, 404)
        self.assertEqual(self.update(diet_type="vegan").status_code, 404)
        self.assertEqual(self.client.post(ROOT, {"diet_type": "vegan"}, format="json").status_code, 201)
        self.assertEqual(self.create().status_code, 400)
        self.assertEqual(DietaryPreferences.objects.count(), 1)

    def test_partial_and_clear(self):
        self.create()
        result = self.update(allergies=[], favorite_ingredients=[], special_diets=[])
        self.assertEqual(result.status_code, 200)
        for key in ("allergies", "favorite_ingredients", "special_diets"):
            self.assertEqual(result.data[key], [])
        self.assertEqual(result.data["excluded_ingredients"], [self.milk])
        self.assertEqual(result.data["diet_type"], "vegetarian")
        self.assertCountEqual(result.data["intolerances"], self.body["intolerances"])

    def test_invalid_values(self):
        self.create()
        for key, values in {
            "diet_type": ["invalid", ["vegan"]],
            "allergies": [["lactose"], ["milk", "milk"]],
            "intolerances": [["milk"]],
            "religious_restrictions": [["unknown"]],
            "favorite_cuisines": [["unknown"]],
            "special_diets": [[{"code": "paleo"}], [{"mode": "strict"}],
                              [{"code": "invalid", "mode": "strict"}],
                              [{"code": "paleo", "mode": "maybe"}],
                              [{"code": "paleo", "mode": m} for m in ("strict", "preferred")]],
            "favorite_ingredients": [[99999999], [self.hidden.pk], [self.apple, self.apple], ["apple"]],
        }.items():
            for value in values:
                with self.subTest(field=key, value=value):
                    self.assertEqual(self.update(**{key: value}).status_code, 400)

    def test_conflicts(self):
        for field, pk in (("favorite_ingredients", self.milk), ("disliked_ingredients", self.apple),
                          ("excluded_ingredients", self.onion)):
            self.assertEqual(self.create(**{field: [pk]}).status_code, 400)
        self.assertFalse(DietaryPreferences.objects.exists())

    def test_patch_checks_existing_and_allows_move(self):
        before = self.create().json()
        self.assertEqual(self.update(allergies=[], favorite_ingredients=[self.onion]).status_code, 400)
        self.assertEqual(self.client.get(ROOT).json(), before)
        result = self.update(disliked_ingredients=[], favorite_ingredients=[self.onion])
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["favorite_ingredients"], [self.onion])

    def test_db_conflict(self):
        self.create()
        with self.assertRaises(IntegrityError), transaction.atomic():
            IngredientPreference.objects.create(preferences=DietaryPreferences.objects.get(),
                                                ingredient_id=self.milk, kind="favorite")

    def test_rollback(self):
        before = self.create().json()
        with patch.object(IngredientPreference.objects, "bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.update(diet_type="vegan", allergies=[], special_diets=[], favorite_ingredients=[])
        self.assertEqual(self.client.get(ROOT).json(), before)

    def test_auth_required(self):
        self.client.credentials()
        for response in (self.client.get(ROOT), self.create(), self.update(allergies=[]),
                         self.client.get(OPTIONS), self.client.get(INGREDIENTS)):
            self.assertEqual(response.status_code, 401)

    def test_isolation(self):
        self.assertEqual(self.create(user=str(self.other.pk)).status_code, 400)
        original = self.create().json()
        self.assertEqual(self.update(user_id=str(self.other.pk)).status_code, 400)
        self.login_as(self.other)
        self.assertEqual(self.client.get(ROOT, {"user": self.user.pk}).status_code, 404)
        self.assertEqual(self.update(allergies=[]).status_code, 404)
        self.create(diet_type="vegan")
        self.update(allergies=[])
        self.login_as(self.user)
        self.assertEqual(self.client.get(ROOT).json(), original)

    def test_split(self):
        self.create()
        groups = split_preferences(DietaryPreferences.objects.get())
        hard, soft = groups["hard"], groups["soft"]
        self.assertEqual(hard["diet_type"], "vegetarian")
        self.assertEqual(hard["special_diets"], ["dairy_free"])
        self.assertEqual(soft["special_diets"], ["low_carb"])
        for field in ("allergies", "intolerances", "religious_restrictions", "excluded_ingredients"):
            self.assertCountEqual(hard[field], self.body[field])
            self.assertNotIn(field, soft)
        for field in ("favorite_cuisines", "favorite_ingredients", "disliked_ingredients"):
            self.assertCountEqual(soft[field], self.body[field])
            self.assertNotIn(field, hard)

    def test_flexitarian(self):
        self.create(diet_type="flexitarian")
        groups = split_preferences(DietaryPreferences.objects.get())
        self.assertNotIn("diet_type", groups["hard"])
        self.assertEqual(groups["soft"]["diet_type"], "flexitarian")

    def test_options_extensible(self):
        options = self.client.get(OPTIONS).json()
        for field, size in (("diet_types", 5), ("special_diets", 8), ("allergies", 15),
                            ("intolerances", 4), ("favorite_cuisines", 14),
                            ("religious_restrictions", 5), ("special_diet_modes", 2)):
            self.assertEqual(len(options[field]), size)
        self.assertTrue({"wheat", "gluten_cereals"} <= set(options["allergies"]))
        self.assertEqual(Allergy.objects.filter(is_group=True).count(), 14)
        Allergy.objects.create(code="example")
        self.assertIn("example", self.client.get(OPTIONS).json()["allergies"])
        self.assertEqual(self.create(allergies=["example"]).status_code, 201)

    def test_ingredient_pages_search_read_only(self):
        page = self.client.get(INGREDIENTS).json()
        self.assertEqual(page["count"], 20)
        self.assertTrue(page["next"])
        second = self.client.get(INGREDIENTS, {"page": 2}).json()
        self.assertFalse(second["next"])
        found = self.client.get(INGREDIENTS, {"search": "RICE"}).json()
        self.assertCountEqual([row["slug"] for row in found["results"]], ["brown-rice", "white-rice"])
        self.assertEqual(self.client.post(INGREDIENTS, {}).status_code, 405)

    def test_seed_is_idempotent(self):
        Ingredient.objects.filter(pk=self.apple).update(is_active=False)
        before = list(Ingredient.objects.values())
        call_command("seed_ingredients", stdout=StringIO())
        self.assertEqual(list(Ingredient.objects.values()), before)
