from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal as D
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from ingredients.models import Ingredient
from recipes.test_nutrition import facts

from .models import BulkReceipt, InventoryItem, StockMovement, StockThreshold
from .tests import ROOT, authenticated


class StockTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("cook@example.org")
        self.other = get_user_model().objects.create_user("guest@example.org")
        self.client = authenticated(self.user)
        self.second = authenticated(self.other)
        self.food = Ingredient.objects.create(name="Rice", slug="rice")
        self.base = {"ingredient_id": self.food.pk}
        self.limit = ROOT + f"thresholds/{self.food.pk}/"

    def add(self, quantity=None, unit="g", **extra):
        response = self.client.post(ROOT, dict(self.base, quantity=quantity, unit=unit, **extra), format="json")
        self.assertEqual(response.status_code, 201, response.content[:250])
        return ROOT + response.data["id"] + "/"

    def move(self, path, kind, quantity=None, unit=None, status=201, key=None, **extra):
        data = dict(movement_type=kind, **extra)
        if kind != "unit_conversion":
            data["quantity"] = quantity
        if unit:
            data["unit"] = unit
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        response = self.client.post(path + "movements/", data, format="json", **headers)
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def summary(self, status=None):
        result = self.client.get(ROOT + "stock-summary/", {"ingredient_id": self.food.pk})
        self.assertEqual(result.status_code, 200, result.content[:200])
        row = result.json()["results"][0]
        if status:
            self.assertEqual(row["status"], status)
        return row

    def threshold(self, quantity, unit):
        response = self.client.put(self.limit, {"quantity": quantity, "unit": unit}, format="json")
        self.assertIn(response.status_code, (200, 201), response.content[:150])

    def test_consumption_purchase_and_overdraft(self):
        first = self.add(1000)
        use = self.move(first, "consumption", 250, "g", description="Dinner")
        self.assertEqual(D(use["new_quantity"]), 750)
        self.assertEqual(D(use["previous_quantity"]), 1000)
        second = self.add(500)
        buy = self.move(second, "purchase", 1, "kg")
        self.assertEqual((D(buy["new_quantity"]), buy["new_unit"]), (1500, "g"))
        self.assertEqual((D(buy["quantity"]), buy["unit"]), (1, "kg"))
        third = self.add(200)
        self.move(third, "consumption", 300, "g", status=400)
        self.assertEqual(D(self.client.get(third).data["quantity"]), 200)
        self.assertEqual(self.client.get(third+"movements/").data["count"], 1)
        self.move(third, "waste", 200)
        self.assertEqual(D(self.client.get(third).data["quantity"]), 0)
        self.move(third, "consumption", 1, status=400)

    def test_unknown_measurement_and_zero(self):
        url = self.add(None, "")
        for kind in ("purchase", "consumption", "waste"):
            self.move(url, kind, 200, "g", status=400)
        self.summary("unknown")
        reading = self.move(url, "measurement", 500, "g")
        self.assertIsNone(reading["previous_quantity"])
        self.assertEqual(D(reading["new_quantity"]), 500)
        self.move(url, "adjustment", None)
        self.assertIsNone(self.client.get(url).data["quantity"])
        self.move(url, "measurement", 0)
        self.summary("out_of_stock")
        self.assertEqual(self.client.get(url+"movements/").data["count"], 4)

    def test_exact_conversions_and_precision(self):
        lot = self.add(750, "ml")
        use = self.move(lot, "consumption", "0.25", "L")
        self.assertEqual(D(use["new_quantity"]), 500)
        self.assertEqual(use["conversion"]["type"], "volume")
        converted = self.move(lot, "unit_conversion", unit="L")
        self.assertEqual(D(converted["new_quantity"]), D("0.5"))
        self.move(lot, "purchase", "0.000001", "ml", status=400)
        self.move(lot, "unit_conversion", unit="g", status=400)
        self.assertEqual(self.client.patch(lot, {"unit": "kg"}, format="json").status_code, 400)
        self.assertEqual(D(self.client.get(lot).data["quantity"]), D("0.5"))
        item = self.add("0.000001", "g")
        self.move(item, "consumption", "0.000002", "g", status=400)
        self.move(item, "purchase", 1, "mg")
        self.assertEqual(self.client.get(item).json()["quantity"], "0.001001")
        self.move(self.add("99999999.999999"), "purchase", "0.000001", "g", status=400)

    def test_standards_and_verified_density(self):
        legacy = self.add(1, "cup")
        self.move(legacy, "unit_conversion", unit="ml", status=400)
        for system, expected in (("tr", 10), ("us", 15)):
            lot = self.add(1, "tbsp", unit_system=system)
            self.assertEqual(D(self.move(lot, "unit_conversion", unit="ml")["new_quantity"]), expected)
        self.move(self.add(200, "ml"), "purchase", 1, "cup", status=400)
        facts(self.food, 172217)
        milk = self.add("29.5735", "ml")
        mass = self.move(milk, "unit_conversion", unit="g")
        self.assertEqual(D(mass["new_quantity"]), D("30.5"))
        self.assertEqual(mass["conversion"]["from_evidence"]["portion_id"], "90103")
        self.assertTrue(mass["conversion"]["from_evidence"]["approximate"])
        self.assertEqual(D(self.move(milk, "unit_conversion", unit="ml")["new_quantity"]), D("29.5735"))
        self.food.nutrition.dataset_version = "other"
        self.food.nutrition.save()
        self.move(milk, "unit_conversion", unit="g", status=400)

    def test_summary_across_lots_thresholds_and_gaps(self):
        x = self.add(500, storage_location="pantry")
        y = self.add(1, "kg", storage_location="refrigerator")
        self.threshold(1500, "g")
        self.assertEqual(D(self.summary("sufficient")["known_total"]), 1500)
        self.threshold(2, "kg")
        self.assertEqual(D(self.summary("low_stock")["known_total"]), D("1.5"))
        self.assertEqual(self.client.get(ROOT+"low-stock/").data["count"], 1)
        self.assertEqual(self.client.get(ROOT+"thresholds/").data["count"], 1)
        self.assertEqual(self.client.get(self.limit).data["unit"], "kg")
        self.assertEqual(self.client.delete(self.limit).status_code, 204)
        self.client.delete(y)
        unknown = self.add(None, "")
        result = self.summary("unknown")
        self.assertFalse(result["complete"])
        self.assertEqual((D(result["known_total"]), result["unknown_lot_count"]), (500, 1))
        self.client.delete(unknown)
        volume = self.add(1, "L")
        self.assertEqual(len(self.summary("unknown")["groups"]), 2)
        self.assertIsNone(self.summary()["known_total"])
        self.assertEqual(InventoryItem.objects.count(), 2)
        self.client.delete(volume)
        self.move(x, "consumption", 500)
        self.summary("out_of_stock")
        self.assertEqual(self.client.get(ROOT+"low-stock/").data["count"], 1)
        self.assertEqual(self.client.put(self.limit, dict(quantity=-1, unit="g"), format="json").status_code, 400)

    def test_crud_ledger_and_deleted_lot(self):
        item = self.add(500)
        self.client.patch(item, {"note": "hello", "storage_location": "pantry"}, format="json")
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(self.client.patch(item, {"unit": "kg"}, format="json").data["quantity"], "0.500000")
        self.client.patch(item, {"quantity": "0.4"}, format="json")
        self.client.patch(item, {"quantity": None}, format="json")
        self.client.patch(item, {"quantity": "0"}, format="json")
        self.assertEqual(self.client.delete(item).status_code, 204)
        self.assertFalse(InventoryItem.objects.exists())
        rows = self.client.get(item+"movements/").data["results"]
        self.assertEqual([r["movement_type"] for r in rows], ["removal", "measurement", "adjustment",
                                                                "adjustment", "unit_conversion", "initial"])
        self.assertTrue(all(r["inventory_item_id"] == item.split("/")[-2] for r in rows))
        self.assertTrue(all(r["ingredient_name"] == "Rice" for r in rows))
        self.assertEqual(rows[0]["storage_location"], "pantry")
        self.assertIsNone(rows[0]["new_quantity"])
        self.assertEqual(self.client.get(item).status_code, 404)
        self.assertEqual(self.client.post(item+"movements/", {"movement_type": "purchase", "quantity": 2},
                                          format="json").status_code, 404)
        self.assertFalse(StockMovement.objects.filter(item__isnull=False).exists())
        event = StockMovement.objects.first()
        with self.assertRaises(ValueError):
            event.delete()
        with self.assertRaises(ValueError):
            event.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            StockMovement.objects.filter(pk=event.pk).update(description="forged")
            with connection.cursor() as db:
                db.execute("SET CONSTRAINTS inventory_history_immutable IMMEDIATE")

    def test_retry_after_later_writes(self):
        item = self.add(50)
        first = self.move(item, "purchase", 10, key="purchase")
        self.move(item, "consumption", 3)
        self.assertEqual(first, self.move(item, "purchase", 10, key="purchase"))
        self.move(item, "purchase", 11, status=409, key="purchase")
        self.assertEqual(D(self.client.get(item).data["quantity"]), 57)
        self.assertEqual(StockMovement.objects.count(), 3)
        self.client.delete(item)
        self.assertEqual(self.move(item, "purchase", 10, key="purchase"), first)

    def test_replay_create_patch_delete_and_bulk(self):
        headers = {"HTTP_IDEMPOTENCY_KEY": "add"}
        post = lambda: self.client.post(ROOT, self.base, format="json", **headers)
        row = post().json()
        path = ROOT + row["id"] + "/"
        headers["HTTP_IDEMPOTENCY_KEY"] = "set"
        change = lambda: self.client.patch(path, dict(quantity=5, unit="g"), format="json", **headers)
        first = change().json()
        self.move(path, "waste", 1)
        self.assertEqual(change().json(), first)
        headers["HTTP_IDEMPOTENCY_KEY"] = "add"
        self.assertEqual(post().json(), row)
        headers["HTTP_IDEMPOTENCY_KEY"] = "delete"
        for _ in range(2):
            self.assertEqual(self.client.delete(path, **headers).status_code, 204)
        self.assertEqual(StockMovement.objects.count(), 4)
        for code in [201, 200]:
            reply = self.client.post(ROOT+"bulk/", {"items": [self.base]*2}, format="json",
                                     HTTP_IDEMPOTENCY_KEY="bulk")
            self.assertEqual(reply.status_code, code)
        self.assertEqual(StockMovement.objects.filter(movement_type="initial").count(), 3)

    def test_rollback_on_ledger_or_receipt_error(self):
        item = self.add(300)
        for method in ("inventory.stock.StockMovement.save", "inventory.views.BulkReceipt.objects.create"):
            with patch(method, side_effect=IntegrityError):
                with self.assertRaises(IntegrityError):
                    self.move(item, "purchase", 2, key="retry")
            self.assertEqual(D(self.client.get(item).data["quantity"]), 300)
            self.assertEqual(StockMovement.objects.count(), 1)
            self.assertFalse(BulkReceipt.objects.exists())
        self.move(item, "purchase", 2, key="retry")
        self.assertEqual(StockMovement.objects.count(), 2)

    def test_security_and_filters(self):
        url = self.add(300)
        past = timezone.now() - timedelta(days=4)
        self.move(url, "waste", 20, occurred_at=past.isoformat())
        self.threshold(500, "g")
        for path in ["movements/", "stock-summary/", "low-stock/", "thresholds/", url[len(ROOT):]+"movements/"]:
            self.assertEqual(APIClient().get(ROOT+path).status_code, 401)
        self.assertEqual(self.second.get(url+"movements/").status_code, 404)
        self.assertEqual(self.second.post(url+"movements/", dict(movement_type="purchase", quantity=3),
                                         format="json").status_code, 404)
        for path in ["movements/", "stock-summary/", "low-stock/", "thresholds/"]:
            self.assertEqual(self.second.get(ROOT+path).data["count"], 0)
        self.assertEqual(self.second.get(self.limit).status_code, 404)
        day = timezone.localdate(past).isoformat()
        response = self.client.get(ROOT+"movements/", dict(ingredient_id=self.food.pk, movement_type="waste",
                                                          start_date=day, end_date=day, page_size=1))
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(self.client.get(ROOT+"movements/?page_size=1&page=2").data["count"], 2)
        self.assertEqual(self.client.get(ROOT+"movements/?start_date=2026-10-01&end_date=2026-01-01").status_code, 400)
        for method in ("patch", "delete"):
            self.assertEqual(getattr(self.client, method)(url+"movements/").status_code, 405)
        for data in ({"movement_type": "initial"}, {"movement_type": "removal"},
                     {"movement_type": "purchase", "quantity": -1}, {"movement_type": "consumption", "quantity": 0},
                     {"movement_type": "waste", "quantity": 1, "unit": "wrong"},
                     {"movement_type": "measurement", "quantity": None}, {"movement_type": "adjustment"},
                     {"movement_type": "purchase", "quantity": 1, "user": str(self.other.pk)}):
            self.assertEqual(self.client.post(url+"movements/", data, format="json").status_code, 400)
        self.assertEqual(self.client.get(ROOT+"movements/").data["count"], 2)

    def test_unit_patch_and_stock_replay(self):
        payload = {"items": [dict(self.base, quantity=1000, unit="g")]}
        def send():
            return self.client.post(ROOT + "bulk/", payload, format="json", HTTP_IDEMPOTENCY_KEY="lots")

        initial = send().json()["items"][0]
        path = ROOT + initial["id"] + "/"
        self.assertEqual(self.client.patch(path, {"quantity": 1000, "unit": "kg"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"quantity": 1, "unit": "kg"}, format="json").status_code, 200)
        self.move(path, "consumption", "0.25", "kg")
        replay = send().json()["items"][0]
        self.assertEqual((initial["quantity"], initial["unit"]), (replay["quantity"], replay["unit"]))
        self.assertEqual(D(self.client.get(path).json()["quantity"]), D("0.75"))
        self.assertEqual(StockMovement.objects.count(), 3)

    def test_new_food_keeps_prior_identity(self):
        path = self.add(2, "kg")
        other = Ingredient.objects.create(name="Beans", slug="beans")
        self.assertEqual(self.client.patch(path, {"ingredient_id": other.pk}, format="json").status_code, 200)
        entries = self.client.get(path + "movements/").json()["results"]
        self.assertEqual([(e["ingredient_id"], e["movement_type"]) for e in entries],
                         [(other.pk, "initial"), (self.food.pk, "removal"), (self.food.pk, "initial")])
        self.assertEqual(self.client.get(ROOT+"movements/?ingredient_id="+str(other.pk)).data["count"], 1)

    def test_unknown_stock_and_unavailable_conversions(self):
        path = self.add(1, "piece")
        self.threshold(100, "g")
        self.assertIsNone(self.summary("unknown")["known_total"])
        self.assertEqual(self.client.get(ROOT+"low-stock/").data["count"], 0)
        self.move(path, "purchase", 1, "g", status=400)
        self.move(path, "unit_conversion", unit="g", status=400)
        self.assertEqual(self.client.get(path+"movements/").data["count"], 1)
        self.assertEqual(self.second.delete(self.limit).status_code, 404)
        self.assertEqual(self.client.get(self.limit).status_code, 200)
        self.assertEqual(self.client.put(self.limit, {"quantity": 1, "unit": "cup"}, format="json").status_code, 400)
        self.assertEqual(self.client.get(ROOT+"thresholds/").data["count"], 1)

    def test_db_immutability_and_removing_owner(self):
        lot = self.add(42)
        self.move(lot, "waste", 2)
        self.client.delete(lot)
        with self.assertRaises(IntegrityError), transaction.atomic():
            StockMovement.objects.filter(user=self.user).delete()
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        self.assertEqual(StockMovement.objects.count(), 3)
        self.user.delete()
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_bounded_queries(self):
        self.add(300)
        def count(path):
            with CaptureQueriesContext(connection) as sql:
                data = self.client.get(ROOT+path+"?page_size=100")
                self.assertEqual(data.status_code, 200)
                self.assertGreater(data.data["count"], 0)
            return len(sql)

        paths = ["stock-summary/", "movements/", "low-stock/"]
        self.threshold(500, "g")
        before = [count(path) for path in paths]
        for i in range(25):
            food = Ingredient.objects.create(name=f"Rice-{i}", slug=f"rice-{i}")
            InventoryItem.objects.create(user=self.user, ingredient=food, quantity=0, unit="g")
        self.assertEqual(before, [count(path) for path in paths])
        self.assertLessEqual(max(before), 5)


class StockRaceTests(TransactionTestCase):
    def test_concurrent_debits_and_same_key(self):
        user = get_user_model().objects.create_user("stock@example.org")
        item = InventoryItem.objects.create(user=user, ingredient=Ingredient.objects.create(name="Bean", slug="bean"),
                                            quantity=500, unit="g")
        path = ROOT + str(item.pk) + "/movements/"

        def race(kind, key):
            start = Barrier(2)
            def run(i):
                try:
                    client = authenticated(user)
                    start.wait(timeout=10)
                    return client.post(path, dict(movement_type=kind, quantity=400), format="json",
                                       HTTP_IDEMPOTENCY_KEY=key+str(i) if kind=="consumption" else key).status_code
                finally:
                    connections.close_all()
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(run, range(2)))

        self.assertCountEqual(race("consumption", "take"), [201, 400])
        item.refresh_from_db()
        self.assertEqual(item.quantity, 100)
        self.assertEqual(race("purchase", "add"), [201, 201])
        item.refresh_from_db()
        self.assertEqual(item.quantity, 500)
        self.assertEqual(StockMovement.objects.count(), 2)
