from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient, IngredientAlias, IngredientCategory, IngredientTranslation

from .models import BulkReceipt, InventoryItem

ROOT = "/api/v1/inventory/"


def authenticated(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(user)))
    return client


class InventoryTests(APITestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.org")
        self.other = get_user_model().objects.create_user("other@example.org")
        self.client = authenticated(self.owner)
        self.second = authenticated(self.other)
        self.group = IngredientCategory.objects.create(name="Greens", slug="greens")
        self.food = Ingredient.objects.create(name="Spinach", slug="spinach", category=self.group)
        self.apple = Ingredient.objects.create(name="Apple", slug="apple")
        IngredientTranslation.objects.create(ingredient=self.food, language_code="tr", display_name="Ispanak")
        IngredientTranslation.objects.create(ingredient=self.food, language_code="en", display_name="Spinach")
        IngredientAlias.objects.create(ingredient=self.food, language_code="tr", alias="Kuzu ıspanak")
        self.data = {"ingredient_id": self.food.pk, "storage_location": "refrigerator"}

    def create(self, **data):
        response = self.client.post(ROOT, {**self.data, **data}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()

    def bulk(self, items, key="inventory-1", client=None):
        return (client or self.client).post(ROOT + "bulk/", {"items": items}, format="json",
                                             HTTP_IDEMPOTENCY_KEY=key)

    def test_jwt(self):
        anon = APIClient()
        for url in ("", "summary/", "storage-locations/", f"{uuid4()}/"):
            self.assertEqual(anon.get(ROOT + url).status_code, 401)
        self.assertEqual(anon.post(ROOT, self.data, format="json").status_code, 401)
        self.assertEqual(anon.post(ROOT + "bulk/", {}, format="json").status_code, 401)
        self.assertEqual(anon.delete(ROOT + str(uuid4()) + "/").status_code, 401)
        self.assertEqual(anon.patch(ROOT + str(uuid4()) + "/", {}, format="json").status_code, 401)

    def test_locations(self):
        response = self.client.get(ROOT + "storage-locations/", HTTP_ACCEPT_LANGUAGE="tr-TR").json()
        self.assertEqual([item["code"] for item in response],
                         ["refrigerator", "freezer", "pantry", "countertop", "other"])
        self.assertEqual(response[0]["name"], "Buzdolabı")
        en = self.client.get(ROOT + "storage-locations/?lang=en").json()
        self.assertEqual(en[1]["name"], "Freezer")

    def test_partial_update_and_ownership(self):
        row = self.create(note="personal")
        self.assertEqual(UUID(row["id"]).version, 4)
        self.assertIsNone(row["quantity"])
        self.assertFalse(row["quantity_known"])
        self.assertNotIn("user", row)
        self.assertEqual(row["source"], "manual")
        url = ROOT + row["id"] + "/"
        for method in ("get", "patch", "delete"):
            self.assertEqual(getattr(self.second, method)(url).status_code, 404)
        self.assertEqual(self.second.get(ROOT).json()["count"], 0)
        self.assertEqual(self.second.get(ROOT + "summary/").json()["total_items"], 0)
        response = self.client.patch(url, {"quantity": 0, "unit": "g"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["quantity"], "0.000000")
        self.assertTrue(response.data["quantity_known"])
        self.assertEqual(response.data["note"], "personal")
        self.assertEqual(response.data["added_at"], row["added_at"])
        self.assertEqual(self.client.patch(url, {"unit": ""}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"user": str(self.other.pk)}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"quantity": None}, format="json").status_code, 200)
        self.assertIsNone(self.client.get(url).json()["quantity"])
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertTrue(Ingredient.objects.filter(pk=self.food.pk).exists())

    def test_patch_validates_merged_unit_and_preserves_ownership(self):
        first = self.create(unit="g", quantity="1.75", note="private")
        url = ROOT + first["id"] + "/"
        for payload in ({"source": "barcode"}, {"ingredient_id": 99999999}, {"quantity": -1},
                        {"unit": "large_egg"}, {"storage_location": "roof"}, {}):
            self.assertEqual(self.client.patch(url, payload, format="json").status_code, 400)
        self.assertEqual(self.client.get(url).json(), first)
        saved = self.client.patch(url, {"ingredient_id": self.apple.pk, "storage_location": "pantry"},
                                  format="json").json()
        self.assertEqual((saved["ingredient_name"], saved["quantity"], saved["unit"]), ("Apple", "1.750000", "g"))
        self.assertEqual(saved["note"], "private")
        self.assertEqual(saved["storage_location"], "pantry")
        self.assertEqual(self.second.get(url).status_code, 404)

    def test_lots_and_summary(self):
        self.create()
        self.create(storage_location="freezer", quantity="0.000001", unit="kg")
        self.create(storage_location="freezer", quantity=0, unit="piece")
        self.create(ingredient_id=self.apple.pk, storage_location="other")
        self.second.post(ROOT, self.data, format="json")
        summary = self.client.get(ROOT + "summary/").json()
        self.assertEqual(summary["total_items"], 4)
        self.assertEqual(summary["unique_ingredients"], 2)
        self.assertEqual(summary["unknown_quantity_count"], 2)
        self.assertEqual(summary["by_location"], dict(refrigerator=1, freezer=2, pantry=0, countertop=0, other=1))
        for flag in ("true", "false"):
            self.assertEqual(self.client.get(ROOT, {"quantity_known": flag}).json()["count"], 2)
        self.assertEqual(self.client.get(ROOT, {"storage_location": "freezer", "category": "greens",
                                                "quantity_known": "true"}).json()["count"], 2)

    def test_translation_search_sort_pages(self):
        spinach = self.create()
        apple = self.create(ingredient_id=self.apple.pk)
        for term in ("Spinach", "ISPANAK", "kuzu ispanak", "ıspanak"):
            response = self.client.get(ROOT, {"search": term, "lang": "tr", "ordering": "name"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([r["ingredient_name"] for r in response.json()["results"]], ["Ispanak"])
        self.assertEqual(self.client.get(ROOT, {"ordering": "added_at"}).json()["results"][0]["id"], spinach["id"])
        self.assertEqual(self.client.get(ROOT, {"ordering": "-added_at"}).json()["results"][0]["id"], apple["id"])
        self.assertEqual(self.client.get(ROOT, {"ordering": "name"}).json()["results"][0]["id"], apple["id"])
        self.assertEqual(self.client.get(ROOT, {"ordering": "-name"}).json()["results"][0]["id"], spinach["id"])
        self.bulk([self.data]*10)
        page = self.client.get(ROOT).json()
        self.assertEqual((page["count"], len(page["results"])), (12, 10))
        tail = self.client.get(ROOT, {"page": 2}).json()["results"]
        self.assertEqual(len({r["id"] for r in page["results"] + tail}), 12)

    def test_invalid(self):
        hidden = Ingredient.objects.create(name="Inactive", slug="inactive", is_active=False)
        for fields in ({"ingredient_id": -2}, {"ingredient_id": hidden.pk}, {"unit": "large_egg"},
                       {"quantity": "-0.1", "unit": "g"}, {"quantity": 0}, {"quantity": "NaN", "unit": "g"},
                       {"quantity": "0.0000001", "unit": "g"}, {"storage_location": "roof"}, {"unit": "wrong"},
                       {"user_id": str(self.other.pk)}, {"user": str(self.owner.pk)}, {"source": "barcode"},
                       {"note": "a"*1001}):
            self.assertEqual(self.client.post(ROOT, {**self.data, **fields}, format="json").status_code, 400, fields)
        self.assertFalse(InventoryItem.objects.exists())
        for q in ("ordering=note", "page_size=101", "storage_location=x", "quantity_known=nope", "lang=fr",
                  "page=0", "search=a&search=b"):
            self.assertEqual(self.client.get(ROOT + "?" + q).status_code, 400, q)
        with self.assertRaises(IntegrityError), transaction.atomic():
            InventoryItem.objects.create(user=self.owner, ingredient=self.food, quantity=-1, unit="g")

    def test_retry_and_conflict(self):
        body = [self.data, dict(self.data, storage_location="pantry", quantity=1, unit="kg")]
        response = self.bulk(body)
        self.assertEqual(response.status_code, 201, response.data)
        replay = self.bulk(body)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(response.data, replay.data)
        self.assertEqual(self.bulk(body[::-1]).status_code, 409)
        self.assertEqual(self.bulk(body, client=self.second).status_code, 201)
        self.assertEqual(InventoryItem.objects.count(), 4)
        self.client.delete(ROOT + response.data["items"][0]["id"] + "/")
        self.assertEqual(self.bulk(body).status_code, 409)
        self.assertEqual(InventoryItem.objects.count(), 3)

    def test_retry_after_edit_preserves_changes(self):
        first = self.bulk([self.data]).data["items"][0]
        self.client.patch(ROOT + first["id"] + "/", {"note": "opened"}, format="json")
        replay = self.bulk([self.data])
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data["items"][0]["note"], "opened")
        self.assertEqual(self.client.post(ROOT + "bulk/", {"items": [self.data]}, format="json").status_code, 400)

    def test_atomic_validation_and_write_failure(self):
        for items in ([], [self.data]*101, [self.data, {"ingredient_id": 9999999}],
                      [self.data, dict(self.data, source="barcode")], [self.data, dict(self.data, quantity=-1)]):
            self.assertEqual(self.bulk(items).status_code, 400)
        self.assertEqual(self.bulk([self.data], "").status_code, 400)
        with patch.object(BulkReceipt.objects, "create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.bulk([self.data, self.data])
        self.assertEqual(InventoryItem.objects.count(), 0)
        self.assertEqual(BulkReceipt.objects.count(), 0)
        self.assertEqual(self.bulk([self.data]).status_code, 201)

    def test_bounded_queries(self):
        def queries():
            expected = InventoryItem.objects.count()
            with CaptureQueriesContext(connection) as sql:
                response = self.client.get(ROOT, {"ordering": "name", "lang": "tr", "page_size": 100})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["count"], expected)
            return len(sql)

        self.create()
        baseline = queries()
        more = [Ingredient.objects.create(name=f"Food {i}", slug=f"fresh-{i}") for i in range(40)]
        self.assertEqual(self.bulk([{"ingredient_id": food.pk} for food in more]).status_code, 201)
        self.assertEqual(queries(), baseline)
        self.assertLessEqual(baseline, 4)


class ConcurrentInventoryTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("parallel@example.org")
        self.food = Ingredient.objects.create(name="Rice", slug="rice")

    def parallel(self, operation):
        barrier = Barrier(2)

        def run(index):
            try:
                client = authenticated(self.user)
                barrier.wait(timeout=10)
                return operation(client, index)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as group:
            return list(group.map(run, range(2)))

    def test_simultaneous_retries(self):
        def send(client, _):
            return client.post(ROOT + "bulk/", {"items": [{"ingredient_id": self.food.pk}]}, format="json",
                               HTTP_IDEMPOTENCY_KEY="shared").status_code

        self.assertCountEqual(self.parallel(send), [201, 200])
        self.assertEqual(InventoryItem.objects.count(), 1)
        self.assertEqual(BulkReceipt.objects.count(), 1)

    def test_disjoint_patches(self):
        item = InventoryItem.objects.create(user=self.user, ingredient=self.food)
        changes = [{"note": "opened"}, {"quantity": "0.5", "unit": "kg"}]
        self.assertEqual(self.parallel(lambda c, i: c.patch(ROOT + str(item.pk) + "/", changes[i],
                                                           format="json").status_code), [200, 200])
        item.refresh_from_db()
        self.assertEqual((item.note, item.quantity, item.unit), ("opened", 0.5, "kg"))
