from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient
from inventory.models import InventoryItem, StockMovement, StockThreshold

from .models import ShoppingItem, ShoppingList, Transfer

ROOT = "/api/v1/shopping/lists/"


def client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(user)))
    return client


def line(item, quantity, **kwargs):
    return dict(item_id=str(item.pk), quantity=str(quantity), storage_location="pantry",
                purchased_date=timezone.localdate().isoformat()) | kwargs


class Fixture:
    def setUp(self):
        self.user = get_user_model().objects.create_user("buyer@example.org")
        self.other = get_user_model().objects.create_user("guest@example.org")
        self.client = client_for(self.user)
        self.guest = client_for(self.other)
        self.food = Ingredient.objects.create(name="Tomato", slug="tomato")
        self.row = ShoppingList.objects.create(user=self.user, name="Market")
        self.url = ROOT + str(self.row.pk) + "/"
        self.items = self.url + "items/"

    def manual(self, **fields):
        return ShoppingItem.objects.create(shopping_list=self.row, ingredient=self.food, **(
            dict(unit="g", required_quantity=1000, purchased_quantity=600) | fields))

    def recipe(self, quantity, unit="g", **kwargs):
        from recipes.models import Recipe

        recipe = Recipe.objects.create(**(dict(name_tr="Salata", name_en="Salad", prep_minutes=2,
            cook_minutes=0, difficulty="beginner", default_servings=2, is_system=True) | kwargs))
        recipe.ingredients.create(position=1, ingredient=self.food, quantity=quantity, unit=unit)
        return {"recipe_id": str(recipe.pk)}

    def post(self, action, body, status=200, key=None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        response = self.client.post(self.url + action + "/", body, format="json", **headers)
        self.assertEqual(response.status_code, status, response.content[:500])
        return response.json()


class ShoppingTests(Fixture, APITestCase):
    def test_two_recipes_deduct_once_and_threshold(self):
        self.manual(note="Separate")
        InventoryItem.objects.create(user=self.user, ingredient=self.food, quantity=200, unit="g",
            expiration_type="use_by", expiration_date_source="product_label",
            expiration_date=timezone.localdate() + timedelta(days=5))
        InventoryItem.objects.create(user=self.other, ingredient=self.food, quantity=999, unit="g")
        choices = dict(recipes=[self.recipe(300), self.recipe(400)])
        preview = self.post("from-recipes", choices)
        self.assertEqual(preview["items"][0]["required_quantity"], "500")
        self.assertEqual(self.row.items.count(), 1)
        result = self.post("from-recipes", dict(**choices, confirm=True, preview_token=preview["preview_token"]))
        key = result["items"][0]["item_id"]
        item = ShoppingItem.objects.get(pk=key)
        self.assertEqual(item.recipes.count(), 2)
        self.assertEqual(item.required_quantity, 500)
        self.post("from-recipes", dict(**choices, confirm=True))
        self.assertEqual(self.row.items.count(), 2)
        StockThreshold.objects.create(user=self.user, ingredient=self.food, quantity=600, unit="g")
        self.assertEqual(self.post("from-low-stock", {"confirm": True})["items"][0]["required_quantity"], "500")
        self.assertEqual(self.client.patch(self.items + key + "/", {"purchased_quantity": 300},
                                           format="json").status_code, 200)
        self.post("from-recipes", dict(**choices, confirm=True))
        item.refresh_from_db()
        self.assertEqual(item.purchased_quantity, 300)
        self.assertEqual(self.row.items.get(source="manual").note, "Separate")

    def test_scale_optional_unknown_expired(self):
        from recipes.models import Recipe

        choice = self.recipe(1, "kg")
        recipe = Recipe.objects.get(pk=choice["recipe_id"])
        recipe.ingredients.create(position=2, ingredient=self.food, quantity=500, unit="g", optional=True)
        def needs(**options):
            return self.post("from-recipes", {"recipes": [choice | options]})["items"][0]

        self.assertEqual(needs(include_optional=True)["required_quantity"], "1500")
        self.assertEqual(needs(servings=1)["required_quantity"], "500")
        self.assertEqual(needs(servings=1, optional_positions=[2])["required_quantity"], "750")
        InventoryItem.objects.create(user=self.user, ingredient=self.food, unit="kg", quantity=5,
            expiration_type="use_by", expiration_date_source="product_label",
            expiration_date=timezone.localdate() - timedelta(days=1))
        self.assertEqual(needs()["required_quantity"], "1000")
        InventoryItem.objects.create(user=self.user, ingredient=self.food, unit="g", quantity=None,
            expiration_type="use_by", expiration_date_source="product_label",
            expiration_date=timezone.localdate() + timedelta(days=1))
        row = needs()
        self.assertIsNone(row["required_quantity"])
        self.assertEqual(row["calculation"]["reason"], "unknown_quantity")

    def test_threshold_no_stock_stale_preview_and_access(self):
        StockThreshold.objects.create(user=self.user, ingredient=self.food, quantity=500, unit="g")
        result = self.post("from-low-stock", {})
        self.assertEqual(result["items"][0]["required_quantity"], "500")
        self.manual()
        self.client.patch(self.url, {"description": "Changed"}, format="json")
        self.post("from-low-stock", dict(confirm=True, preview_token=result["preview_token"]), 409)
        self.post("from-recipes", {"recipes": [self.recipe(1, is_system=False, creator=self.other)]}, 404)
        self.post("from-recipes", {"recipes": [self.recipe(1, is_active=False)]}, 404)
        self.assertEqual(self.guest.get(self.url).status_code, 404)
        self.assertEqual(self.guest.get(ROOT).json()["count"], 0)
        self.assertEqual(APIClient().get(ROOT).status_code, 401)

    def test_manual_consolidation_and_validation(self):
        body = dict(ingredient_id=self.food.pk, required_quantity=500, unit="g", merge=True)
        self.post("items", body, 201, "manual")
        self.post("items", body, 201, "manual")
        self.post("items", body | dict(required_quantity=1, unit="kg"), 201)
        self.assertEqual(self.row.items.get().required_quantity, 1500)
        self.post("items", body | dict(unit="pinch"), 201)
        self.assertEqual(self.row.items.count(), 2)
        for change in (dict(unit="wrong"), dict(required_quantity="-1"), dict(required_quantity="0.0000001"),
                       dict(source="recipe"), dict(user=self.other.pk)):
            self.post("items", body | change, 400)
        unknown = self.post("items", dict(ingredient_id=self.food.pk), 201)
        self.assertIsNone(unknown["required_quantity"])
        self.assertIsNone(unknown["pending_quantity"])

    def test_purchase_partial_transfer_and_deletion(self):
        item = self.manual(purchased_quantity=0)
        url = self.items + str(item.pk) + "/"
        response = self.client.patch(url, {"purchased_quantity": "600"}, format="json")
        self.assertEqual(response.json()["pending_quantity"], "400")
        self.assertFalse(InventoryItem.objects.exists())
        data = dict(items=[line(item, "0.2", unit="kg")])
        self.assertTrue(self.post("transfer", data)["preview"])
        self.assertFalse(InventoryItem.objects.exists())
        data.update(confirm=True)
        self.post("transfer", data, 400)
        first = self.post("transfer", data, key="one")
        self.assertEqual(first["items"][0]["transferable_quantity"], "400")
        self.assertEqual(first, self.post("transfer", data, key="one"))
        self.post("transfer", {"items": [line(item, 600)], "confirm": True}, 409, "one")
        self.post("transfer", {"items": [line(item, 400)], "confirm": True}, key="two")
        self.post("transfer", data, 400, "three")
        self.assertEqual(self.client.patch(url, {"checked": False}, format="json").status_code, 400)
        self.assertEqual(InventoryItem.objects.filter(source="shopping_list").count(), 2)
        self.assertEqual(StockMovement.objects.filter(source="shopping_list").count(), 2)
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(Transfer.objects.count(), 2)
        self.assertEqual(InventoryItem.objects.count(), 2)
        self.assertEqual(StockMovement.objects.count(), 2)

    def test_rollback_and_foreign_item(self):
        item = self.manual()
        other = ShoppingList.objects.create(user=self.other, name="Other")
        foreign = ShoppingItem.objects.create(shopping_list=other, ingredient=self.food, unit="g", purchased_quantity=600)
        self.post("transfer", dict(confirm=True, items=[line(item, 100), line(foreign, 100)]), 404, "foreign")
        self.post("transfer", dict(confirm=True, items=[line(item, 500), line(item, 101)]), 400, "excess")
        with patch("shopping.services.Transfer.objects.bulk_create", side_effect=RuntimeError("ledger failure")):
            with self.assertRaises(RuntimeError):
                self.post("transfer", dict(confirm=True, items=[line(item, 600)]), key="rollback")
        item.refresh_from_db()
        self.assertEqual(item.transferred_quantity, 0)
        self.assertFalse(StockMovement.objects.exists())
        self.assertFalse(InventoryItem.objects.exists())

    def test_lifecycle_unknown_and_transfer_preview(self):
        response = self.client.post(ROOT, {"name": "Second"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.get(ROOT + "?status=active&page_size=1").json()["count"], 2)
        item = self.manual(purchased_quantity=0)
        url = self.items + str(item.pk) + "/"
        for checked in (True, False, True):
            response = self.client.patch(url, {"checked": checked}, format="json")
            self.assertEqual(response.json()["checked"], checked)
            self.assertFalse(InventoryItem.objects.exists())
        payload = dict(items=[line(item, 200)])
        token = self.post("transfer", payload)["preview_token"]
        self.client.patch(url, {"purchased_quantity": "800"}, format="json")
        self.post("transfer", payload | dict(confirm=True, preview_token=token), 409, "stale")
        self.assertFalse(InventoryItem.objects.exists())
        for status in ("completed", "archived", "active"):
            response = self.client.patch(self.url, {"status": status}, format="json")
            self.assertEqual(response.json()["status"], status)
            if status == "archived":
                self.post("transfer", payload | dict(confirm=True), 409, "locked")
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        self.assertTrue(ShoppingItem.objects.filter(pk=item.pk, purchased_quantity=800).exists())

    def test_split_lots_and_replay(self):
        item = self.manual()
        payload = dict(items=[line(item, 200), line(item, 400, storage_location="freezer")], confirm=True)
        data = self.post("transfer", payload, key="split")
        self.assertEqual(len({row["lot_id"] for row in data["items"]}), 2)
        self.assertEqual(self.post("transfer", payload, key="split"), data)
        self.assertEqual(StockMovement.objects.count(), 2)
        self.assertEqual(Transfer.objects.count(), 2)
        self.assertEqual(self.guest.get(self.items).status_code, 404)

    def test_threshold_only_and_incompatible_groups(self):
        StockThreshold.objects.create(user=self.user, ingredient=self.food, quantity=1, unit="kg")
        result = self.post("from-low-stock", {"confirm": True})
        self.assertEqual(result["items"][0]["required_quantity"], "1000")
        result = self.post("from-recipes", dict(recipes=[self.recipe(10, "pinch")], confirm=True))
        self.assertEqual({row["unit"] for row in result["items"]}, {"g", "pinch"})
        self.assertEqual(self.row.items.count(), 2)
        self.assertEqual(self.post("from-recipes", {"recipes": [], "replace": True, "confirm": True})["items"][0]["source"],
                         "low_stock")
        self.assertEqual(self.client.get(self.items + "?source=low_stock").json()["count"], 1)

    def test_owner_threshold_and_lot_validation(self):
        StockThreshold.objects.create(user=self.other, ingredient=self.food, quantity=400, unit="g")
        self.post("from-low-stock", {"ingredient_ids": [self.food.pk]}, 404)
        item = self.manual()
        invalid = [
            line(item, -1), line(item, 1, unit="invalid"), line(item, 1, unit="cup"),
            line(item, 1, purchased_date=(timezone.localdate() + timedelta(days=3)).isoformat()),
            line(item, 1, storage_location="outside"), line(item, 1, ingredient_id=self.food.pk),
        ]
        for bad in invalid:
            self.post("transfer", dict(items=[bad], confirm=True), 400, "retry-validation")
        self.assertFalse(InventoryItem.objects.exists())
        self.assertEqual(self.client.post(self.url + "transfer/", [], format="json").status_code, 400)
        self.assertEqual(self.client.get(self.items + "?page_size=500").status_code, 400)
        self.assertEqual(self.client.get(self.items + "?ordering=-unknown").status_code, 400)

    def test_expiration_and_refresh_after_transfer(self):
        body = dict(recipes=[self.recipe(500)], confirm=True)
        row = self.post("from-recipes", body)["items"][0]
        item = ShoppingItem.objects.get(pk=row["item_id"])
        self.client.patch(self.items + str(item.pk) + "/", {"purchased_quantity": "300"}, format="json")
        bought = line(item, 250, expiration_type="use_by", expiration_date_source="product_label",
                      expiration_date=(timezone.localdate() + timedelta(days=1)).isoformat())
        self.post("transfer", dict(items=[bought], confirm=True), key="purchase")
        self.post("from-recipes", body)
        item.refresh_from_db()
        self.assertEqual(item.purchased_quantity, 300)
        self.assertEqual(item.transferred_quantity, 250)
        self.assertEqual(item.required_quantity - item.purchased_quantity, 200)
        self.assertEqual(self.row.items.count(), 1)

    def test_partial_measurement_validation(self):
        item = self.manual(purchased_quantity=0)
        path = self.items + str(item.pk) + "/"
        self.assertEqual(self.client.patch(path, {"unit": ""}, format="json").status_code, 400)
        item.refresh_from_db()
        self.assertEqual(item.unit, "g")
        self.assertEqual(self.client.patch(path, {"unit": "", "required_quantity": None},
                                           format="json").status_code, 200)
        self.assertEqual(self.client.patch(path, {"checked": True}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(path, {"unit": "g", "purchased_quantity": 100},
                                           format="json").status_code, 200)
        self.assertEqual(self.client.get(self.items).json()["results"][0]["transferable_quantity"], "100")

    def test_query_budget(self):
        self.manual()
        def measure():
            with CaptureQueriesContext(connection) as queries:
                page = self.client.get(self.items + "?lang=tr&group_by=category&page_size=50&ordering=name")
                self.assertEqual(page.status_code, 200)
                self.assertEqual(len(page.json()["groups"]), 1)
            return len(queries)
        baseline = measure()
        for n in range(20):
            self.manual()
        self.assertEqual(baseline, measure())


class TransferConcurrency(Fixture, TransactionTestCase):
    def test_simultaneous_purchase_and_transfer(self):
        item = self.manual()
        barrier = Barrier(2)

        def worker(buy):
            try:
                client = client_for(self.user)
                barrier.wait(timeout=10)
                if buy:
                    return client.patch(self.items + str(item.pk) + "/", {"purchased_quantity": "700"},
                                        format="json").status_code
                return client.post(self.url + "transfer/", dict(items=[line(item, 600)], confirm=True),
                                   format="json", HTTP_IDEMPOTENCY_KEY="parallel").status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(worker, [True, False])), [200, 200])
        item.refresh_from_db()
        self.assertEqual(item.purchased_quantity - item.transferred_quantity, 100)
        self.assertEqual(InventoryItem.objects.get().quantity, 600)

    def test_concurrent_replay(self):
        item = self.manual()
        gate = Barrier(2)

        def submit(_):
            try:
                client = client_for(self.user)
                gate.wait(timeout=10)
                response = client.post(self.url + "transfer/", dict(items=[line(item, 150)], confirm=True),
                                       format="json", HTTP_IDEMPOTENCY_KEY="retry")
                self.assertEqual(response.status_code, 200)
                return response.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(submit, range(2))
        self.assertEqual(first, second)
        item.refresh_from_db()
        self.assertEqual(item.transferred_quantity, 150)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_two_keys_single_balance(self):
        item = self.manual()
        barrier = Barrier(2)

        def worker(key):
            try:
                client = client_for(self.user)
                barrier.wait(timeout=10)
                response = client.post(self.url + "transfer/", dict(items=[line(item, 600)], confirm=True),
                                       format="json", HTTP_IDEMPOTENCY_KEY=key)
                return response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(worker, ["a", "b"])), [200, 400])
        self.assertEqual(Transfer.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 1)
