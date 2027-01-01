from time import perf_counter

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient, IngredientAlias
from profiles.models import DietaryPreferences, KitchenPreferences
from .models import CookingEvent, Recipe, RecipeIngredient, RecipeInteraction
from .test_nutrition import facts

ROOT = "/api/v1/recipes/"


class DiscoveryTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("search@example.org")
        self.other = get_user_model().objects.create_user("private@example.org")
        self.token = "Bearer " + str(AccessToken.for_user(self.user))
        self.client.credentials(HTTP_AUTHORIZATION=self.token)
        self.tomato = Ingredient.objects.create(name="Tomato", slug="tomato")
        self.milk = Ingredient.objects.create(name="Milk", slug="milk")
        call_command("review_ingredients", verbosity=0)
        facts(self.tomato, 101, energy_kcal=100, protein_g=8, sodium_mg=8)
        facts(self.milk, 102, energy_kcal=80, protein_g=4)
        IngredientAlias.objects.create(ingredient=self.tomato, alias="Kırmızı meyve", language_code="tr")
        self.recipe = self.dish("Tomato Soup")
        self.recipe.equipment.add("stove")
        self.line(self.recipe, self.tomato, 1)
        self.line(self.recipe, self.milk, 2, True)
        self.private = self.dish("Private", self.other)
        self.profile = DietaryPreferences.objects.create(user=self.user, diet_type="omnivore")

    def dish(self, name, owner=None):
        return Recipe.objects.create(name_tr="Ispanak Çorbası", name_en=name, description_en="Delicious lunch",
            creator=owner, is_system=not owner, prep_minutes=4, cook_minutes=6, default_servings=2,
            difficulty="beginner", meal_types=["lunch"], cuisine_id="turkish", tags=["quick"], categories=["soup"])

    def line(self, dish, food, pos, optional=False):
        return dish.ingredients.create(ingredient=food, position=pos, unit="g", quantity=100, optional=optional)

    def query(self, count, **params):
        response = self.client.get(ROOT, params)
        self.assertEqual(response.status_code, 200, response.content[:160])
        self.assertEqual(response.data["count"], count, params)
        return response.data["results"]

    def test_auth_and_facets(self):
        self.private.tags = ["hidden"]
        self.private.save()
        for lang in ("tr", "en"):
            data = self.client.get(ROOT+"filters/", {"lang": lang}).json()
            self.assertEqual(data["language"], lang)
            self.assertNotIn("hidden", [r["code"] for r in data["tags"]])
        self.client.credentials()
        for url in (ROOT, ROOT+"filters/"):
            self.assertEqual(self.client.get(url).status_code, 401)

    def test_search(self):
        for term in ("ISPANAK CORBASI", "tomato soup", "tomato soupp", "kirmizi meyve", "delicious",
                     "Türk", "quick", "çorba", "Turkish"):
            self.query(1, search=term)
        self.dish("Tomato Soup Deluxe")
        self.assertEqual(self.query(2, search="tomato soup")[0]["name_en"], "Tomato Soup")

    def test_filters(self):
        self.query(1, meal_type="lunch", cuisine="turkish", category="soup", tags="quick",
                   difficulty="beginner", min_prep_minutes=4, max_cook_minutes=6, max_total_minutes=10,
                   is_system="true", equipment="stove")
        self.query(0, max_total_minutes=9)
        self.query(0, is_system="false")
        ids = f"{self.tomato.pk},{self.milk.pk}"
        self.query(0, include_ingredients=ids)
        self.query(1, include_ingredients=ids, match_mode="any")
        self.query(1, include_ingredients=ids, include_optional="true")
        self.query(0, exclude_ingredients=self.milk.pk, include_optional="true")

    def test_reuse_per_serving_value_as_exact_filter(self):
        self.recipe.default_servings = 3
        self.recipe.save()
        result = self.client.get(f"{ROOT}{self.recipe.pk}/nutrition/").json()
        kcal = result["per_serving_nutrition"]["energy_kcal"]
        self.query(1, min_calories=kcal, max_calories=kcal)
        self.query(0, min_calories="33.33333333333333333334")
        bad = self.client.get(ROOT, {"min_calories": "0." + "1"*61})
        self.assertEqual(bad.status_code, 400)

    def test_numeric(self):
        self.query(1, min_protein=4, max_protein=4, min_calories=50, max_calories=50, max_sodium=4)
        self.query(0, max_fiber=999)
        self.query(0, max_sodium=100, include_optional="true")
        self.query(1, min_calories=90, include_optional="true")
        self.tomato.nutrition.protein_g = 6
        self.tomato.nutrition.save()
        self.query(0, min_protein=4)

    def test_hard_constraints(self):
        self.profile.allergies.add("milk")
        self.query(1, compatible_only="true")
        self.query(0, compatible_only="true", diet_type="omnivore", include_optional="true",
                   use_profile_preferences="false")
        self.query(0, exclude_allergens="milk", include_optional="true")
        self.query(0, special_diets="dairy_free", include_optional="true")
        self.query(0, diet_type="vegan", include_optional="true")
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.diet_type, "omnivore")
        self.assertFalse(self.profile.special_diets.exists())
        self.line(self.recipe, Ingredient.objects.create(name="Mystery", slug="mystery"), 3)
        self.query(0, compatible_only="true")

    def test_optional_allergen_and_profile_are_additive(self):
        self.profile.allergies.add("milk")
        filters = dict(compatible_only="true", exclude_allergens="eggs", min_protein=4,
                       diet_type="omnivore", use_profile_preferences="false")
        self.query(1, **filters)
        self.query(0, include_optional="true", **filters)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.other)))
        DietaryPreferences.objects.create(user=self.other, diet_type="omnivore")
        self.query(1, include_optional="true", **filters)

    def test_missing_nutrients_and_combined_pages(self):
        for metric in ("fiber", "carbs", "fat"):
            self.query(0, **{"min_" + metric: 0})
        expected = []
        for n in range(1, 14):
            dish = self.dish(f"Dish {n}")
            line = self.line(dish, self.tomato, 1)
            line.quantity = n * 100
            line.save()
            if n >= 3:
                expected.append(str(dish.pk))
        filters = dict(search="tomato", category="soup", min_protein=12, max_calories=650,
                       compatible_only="true", ordering="-protein")
        results = self.query(11, **filters) + self.query(11, page=2, **filters)
        self.assertEqual([row["id"] for row in results], expected[::-1])

    def test_kitchen(self):
        kitchen = KitchenPreferences.objects.create(user=self.user, cooking_skill="beginner")
        self.query(0, available_equipment_only="true")
        self.dish("No tools")
        kitchen.equipment_known = True
        kitchen.save()
        self.query(1, available_equipment_only="true")
        kitchen.available_equipment.add("stove")
        self.query(2, available_equipment_only="true", use_profile_skill="true")
        kitchen.max_prep_minutes = 3
        kitchen.save()
        self.query(0, use_profile_time="true")

    def test_personal(self):
        RecipeInteraction.objects.create(user=self.user, recipe=self.recipe, rating=4,
            favorited_at=timezone.now(), recommendation_preference="never")
        CookingEvent.objects.create(user=self.user, recipe=self.recipe, snapshot={}, cooked_at=timezone.now(),
                                    servings=1, fingerprint="demo")
        self.query(1, favorites_only="true", min_average_rating=4, min_my_rating=4, min_rating_count=1,
                   previously_cooked="true")
        self.query(0, never_cooked="true")
        self.query(0, exclude_do_not_recommend="true")
        self.client.credentials(HTTP_AUTHORIZATION="Bearer "+str(AccessToken.for_user(self.other)))
        self.query(0, favorites_only="true")
        self.query(0, previously_cooked="true")
        self.query(0, min_my_rating=1)
        self.query(1, min_average_rating=4)

    def test_advanced_boundaries_and_sort_fields(self):
        from .discovery import ORDERS
        for order in ORDERS:
            self.query(1, ordering="-" + order, search="tomato", max_calories=50)
        for key in ("min_carbs", "max_carbs", "min_fat", "max_fat", "min_fiber", "max_saturated_fat"):
            self.query(0, **{key: 0})
        self.query(0, max_prep_minutes=3)
        self.query(0, min_cook_minutes=7)
        self.query(1, max_total_minutes=10)

    def test_language_and_visibility(self):
        self.assertEqual(self.query(1, lang="tr")[0]["name"], self.recipe.name_tr)
        self.query(0, search="Private")
        self.recipe.is_active = False
        self.recipe.save()
        self.query(0, search="tomato")
        self.query(0, ordering="protein")

    def test_invalid(self):
        for query in ("typo=true", "page=0", "ordering=foo", "min_calories=NaN", "include_optional=1",
                      "min_fat=4&max_fat=2", "search="+"x"*101, "tags="+",".join(map(str, range(21))),
                      "search=a&search=b", "exclude_allergens=nope", "include_ingredients=-2"):
            self.assertEqual(self.client.get(ROOT+"?"+query).status_code, 400, query)

    def test_missing_last_and_ties(self):
        self.dish("Missing")
        for order in ("protein", "-protein"):
            self.assertEqual(self.query(2, ordering=order)[0]["name_en"], "Tomato Soup")

    def test_batch_cost_and_pagination(self):
        def measure(count):
            start = perf_counter()
            with CaptureQueriesContext(connection) as sql:
                result = self.query(count, search="tomato", min_protein=4, compatible_only="true",
                                    ordering="-protein", page="last")
            print(f"Discovery {count}: {len(sql)} queries, {(perf_counter()-start)*1000:.1f} ms")
            return len(sql), result

        baseline, _ = measure(1)
        recipes = Recipe.objects.bulk_create([
            Recipe(name_en=f"Sample {i}", name_tr=f"Ornek {i}", prep_minutes=2, cook_minutes=1,
                   difficulty="beginner", is_system=True, default_servings=2) for i in range(1000)])
        RecipeIngredient.objects.bulk_create([
            RecipeIngredient(recipe=r, ingredient=food, position=pos, unit="g", quantity=100)
            for r in recipes for pos, food in enumerate([self.tomato, self.tomato, self.tomato], 1)])
        cost, results = measure(1001)
        self.assertEqual(cost, baseline)
        self.assertLessEqual(cost, 19)
        self.assertEqual(results[0]["id"], str(self.recipe.pk))
        expected = sorted(str(r.pk) for r in recipes)
        self.assertEqual([x["id"] for x in self.query(1001, ordering="-protein")], expected[:10])
        self.assertEqual(self.query(1, max_calories=50)[0]["name_en"], "Tomato Soup")
