from datetime import timedelta
from time import perf_counter

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient
from inventory.models import InventoryItem, StockMovement
from profiles.models import DietaryPreferences, KitchenPreferences
from .models import Recipe, RecipeIngredient, RecipeInteraction

ROOT = "/api/v1/recipes/"


class AvailabilityTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("lots@example.org")
        self.other = get_user_model().objects.create_user("other@example.org")
        self.login(self.user)
        self.food = Ingredient.objects.create(name="Rice", slug="rice")
        self.extra = Ingredient.objects.create(name="Rice flour", slug="rice-flour")
        self.fields = dict(name_tr="Pilav", name_en="Rice", prep_minutes=3, cook_minutes=15,
                           difficulty="beginner", default_servings=2, is_system=True)
        self.recipe = Recipe.objects.create(**self.fields)
        self.line = self.recipe.ingredients.create(ingredient=self.food, quantity=300, unit="g", position=1)
        self.url = ROOT + str(self.recipe.pk) + "/availability/"

    def login(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def lot(self, quantity, unit="g", days=3, **kwargs):
        return InventoryItem.objects.create(**(dict(
            ingredient=self.food, user=self.user, quantity=quantity, unit=unit if quantity is not None else "",
            expiration_date=timezone.localdate() + timedelta(days=days) if days is not None else None,
            expiration_type="use_by", expiration_date_source="product_label") | kwargs))

    def get_report(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200, response.content[:200])
        return response.json()

    def test_shared_demand_split_across_lots_is_read_only(self):
        self.recipe.ingredients.create(ingredient=self.food, quantity="0.2", unit="kg", position=2)
        self.lot(150, days=1)
        self.lot(350, days=2)
        self.lot(900, user=self.other)

        def snapshot():
            return list(InventoryItem.objects.order_by("pk").values()), StockMovement.objects.count()

        before = snapshot()
        report = self.get_report(servings=2)
        self.assertEqual(report["required_ingredient_count"], 1)
        self.assertEqual(report["max_servings"], 2)
        self.assertEqual(report["ingredients"][0]["required_quantity"], "500")
        self.assertEqual([part["quantity"] for part in report["usage_plan"]], ["150", "350"])
        self.assertEqual(len({part["lot_id"] for part in report["usage_plan"]}), 2)
        self.assertEqual(self.get_report(servings=3)["ingredients"][0]["missing_quantity"], "250")
        self.assertEqual(self.client.get(ROOT + "available/").status_code, 200)
        self.assertEqual(snapshot(), before)

    def test_shortfall_and_scaling(self):
        self.lot(200)
        self.lot(0)
        row = self.get_report()["ingredients"][0]
        self.assertEqual(row["missing_quantity"], "100")
        self.assertEqual(row["quantity_status"], "insufficient")
        self.lot(700)
        self.assertEqual(self.get_report(servings=6)["max_servings"], 6)
        self.assertEqual(self.get_report(servings=7)["availability_status"], "partially_available")

    def test_fefo_and_aggregation(self):
        later = self.lot(500)
        first = self.lot(1, "kg", 1)
        result = self.get_report(servings=8, lang="tr")
        self.assertEqual(result["availability_status"], "available")
        self.assertEqual(result["ingredients"][0]["available_quantity"], "1500")
        self.assertEqual([x["lot_id"] for x in result["usage_plan"]], [str(first.pk), str(later.pk)])
        self.assertEqual([x["quantity"] for x in result["usage_plan"]], ["1000", "200"])
        self.assertEqual(InventoryItem.objects.get(pk=first.pk).quantity, 1)
        self.assertFalse(StockMovement.objects.exists())

    def test_unmeasured_and_incompatible(self):
        self.lot(150)
        lot = self.lot(None)
        result = self.get_report()
        self.assertEqual(result["availability_status"], "uncertain")
        self.assertEqual(result["presence_percentage"], "100")
        self.assertEqual(result["ingredient_coverage_percentage"], "0")
        self.assertIsNone(result["ingredients"][0]["missing_quantity"])
        self.assertEqual(result["max_servings"], 1)
        self.assertTrue(result["max_servings_uncertain"])
        lot.quantity, lot.unit = 3, "pinch"
        lot.save()
        self.assertEqual(self.get_report()["ingredients"][0]["quantity_status"], "incompatible_unit")

    def test_optional_and_repeat(self):
        self.lot(300)
        self.recipe.ingredients.create(ingredient=self.extra, quantity=1, unit="g", position=2, optional=True)
        self.assertEqual(self.get_report()["availability_status"], "available")
        self.assertEqual(self.get_report(optional_positions="2")["missing_ingredients"], [self.extra.pk])
        self.assertEqual(self.get_report(include_optional="true")["ingredient_coverage_percentage"], "50")
        self.recipe.ingredients.create(ingredient=self.food, quantity=100, unit="g", position=3)
        result = self.get_report()
        self.assertEqual(result["required_ingredient_count"], 1)
        self.assertEqual(result["ingredients"][0]["missing_quantity"], "100")
        self.assertEqual(result["max_servings"], 1)

    def test_date_gates(self):
        self.lot(300, days=-1)
        self.lot(300, days=-1, expiration_type="best_before")
        self.lot(300, days=None, expiration_type="unknown", expiration_date_source="unknown")
        self.lot(300, expiration_date_source="manual_estimate")
        result = self.get_report()
        self.assertEqual(result["availability_status"], "available")
        self.assertEqual(result["date_eligible"]["max_servings"], 0)
        self.assertEqual(result["usage_plan"], [])
        self.assertEqual(len(result["review_lots"]), 4)
        self.assertFalse(result["eligible_for_auto_recommendation"])

    def test_scope_and_auth(self):
        self.lot(300)
        self.lot(800, user=self.other, ingredient=self.extra)
        self.assertEqual(APIClient().get(self.url).status_code, 401)
        self.assertEqual(APIClient().get(ROOT + "available/").status_code, 401)
        self.login(self.other)
        self.assertEqual(self.get_report()["availability_status"], "unavailable")
        self.recipe.is_system, self.recipe.creator = False, self.user
        self.recipe.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(ROOT + "available/").json()["count"], 0)

    def test_controls(self):
        self.lot(400)
        KitchenPreferences.objects.create(user=self.user, cooking_skill="beginner", max_prep_minutes=1)
        RecipeInteraction.objects.create(user=self.user, recipe=self.recipe, recommendation_preference="never")
        result = self.get_report()
        self.assertEqual(result["time_status"], "exceeded")
        self.assertEqual(result["recommendation_preference"], "never")
        self.assertFalse(result["eligible_for_auto_recommendation"])
        for query in ({"servings": 0}, {"servings": 21}, {"optional_positions": "1"}, {"unit_system": "x"}):
            self.assertEqual(self.client.get(self.url, query).status_code, 400)

    def test_serving_priority_and_fractional_threshold(self):
        from profiles.models import UserProfile

        self.assertEqual(self.get_report()["servings"], 2)
        UserProfile.objects.create(user=self.user, default_servings=4, height_cm=170, current_weight_kg=65,
                                   birth_date="1990-01-01", sex="unspecified", activity_level="light", goal="maintain")
        self.assertEqual(self.get_report()["servings"], 4)
        self.assertEqual(self.get_report(servings=3)["servings"], 3)
        self.lot("449.999999")
        row = self.get_report(servings=3)["ingredients"][0]
        self.assertEqual(row["missing_quantity"], "0.000001")

    def test_threshold_before_paging_and_owner(self):
        self.lot(300)
        self.recipe.is_system = False
        self.recipe.creator = self.user
        self.recipe.save()
        self.login(self.other)
        self.assertEqual(self.client.get(ROOT + "available/").json()["count"], 0)
        self.login(self.user)
        endpoint = ROOT + "available/"
        for key, value in (("min_match_percentage", "101"), ("max_missing_ingredients", "-1"),
                           ("optional_positions", "2"), ("ordering", "--max_servings")):
            self.assertEqual(self.client.get(endpoint, {key: value}).status_code, 400)

    def test_two_ingredient_limit_and_precise_measurements(self):
        self.recipe.default_servings = 1
        self.recipe.save()
        self.line.quantity = 100
        self.line.save()
        self.recipe.ingredients.create(ingredient=self.extra, quantity=150, unit="g", position=2)
        self.lot(500)
        self.lot(450, ingredient=self.extra)
        self.assertEqual(self.get_report()["max_servings"], 3)
        self.assertEqual(self.get_report(servings=4)["insufficient_ingredients"], [self.extra.pk])
        self.assertEqual(self.get_report(servings=4)["date_eligible"]["max_servings"], 3)

    def test_unknown_lot_does_not_hide_verified_lower_bound(self):
        self.lot(300)
        self.lot(None)
        data = self.get_report()
        self.assertEqual(data["max_servings"], 2)
        self.assertTrue(data["max_servings_uncertain"])
        self.assertEqual(data["availability_status"], "available")
        self.assertIsNone(data["ingredients"][0]["available_quantity"])
        self.assertEqual(len(data["usage_plan"]), 1)

    def test_catalog_query_budget(self):
        self.lot(300)
        DietaryPreferences.objects.create(user=self.user, diet_type="omnivore")
        path = ROOT + "available/"

        def measure():
            start = perf_counter()
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(path, {"ordering": "-max_servings"})
                self.assertEqual(response.status_code, 200, response.content[:120])
            return len(queries), perf_counter() - start, response.json()

        baseline, _, _ = measure()
        recipes = Recipe.objects.bulk_create([Recipe(**self.fields) for _ in range(999)])
        RecipeIngredient.objects.bulk_create([
            RecipeIngredient(recipe=r, ingredient=self.food, quantity=301, unit="g", position=1) for r in recipes])
        count, elapsed, data = measure()
        print(f"Availability: 1 vs 1000 recipes: {baseline}/{count} SQL, {elapsed:.3f}s")
        self.assertEqual(count, baseline)
        self.assertEqual(data["count"], 1000)
        self.assertEqual(len(data["results"]), 10)
        self.assertEqual(data["results"][0]["recipe_id"], str(self.recipe.pk))
        self.assertTrue(data["next"])
        second = self.client.get(path, {"ordering": "-max_servings", "page": 2}).json()
        self.assertEqual(len(second["results"]), 10)
        self.assertTrue({r["recipe_id"] for r in data["results"]}.isdisjoint(
            r["recipe_id"] for r in second["results"]))
        page = self.client.get(path, {"fully_available_only": "true", "min_match_percentage": "100"})
        self.assertEqual(page.json()["count"], 1)
