from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient
from inventory.models import InventoryItem, MovementSource, MovementType, StockMovement

from .models import CookingEvent, CookingStock, Recipe

ROOT = "/api/v1/recipes/"


class CookingFixture:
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


    def send(self, path, body, code=200, key=None):
        headers = dict(HTTP_IDEMPOTENCY_KEY=key) if key else {}
        response = self.client.post(path, body, format="json", **headers)
        self.assertEqual(response.status_code, code, response.content[:290])
        return response.json()

    def cook(self, action):
        return self.url.replace("availability/", "cook/" + action + "/")

    def history(self, pk):
        return ROOT + "cooking-history/" + str(pk) + "/"

    def options(self, **overrides):
        return {"usage": [dict(ingredient_id=self.food.pk, **overrides)]}

    def confirmed(self, body, path=None):
        preview = self.send(path or self.cook("preview"), body)
        return dict(body, preview_token=preview["preview_token"], confirm=True)

class CookingTests(CookingFixture, APITestCase):
    def test_partial_replay_reversal(self):
        lot = self.lot(500)
        body = self.confirmed(self.options(quantity="200"))
        self.assertFalse(StockMovement.objects.exists())
        self.assertFalse(CookingEvent.objects.exists())
        url = self.cook("confirm")
        event = self.send(url, body, 201, "debit")
        self.assertEqual(self.send(url, body, 201, "debit"), event)
        self.send(url, dict(body, servings=4), 409, "debit")
        self.send(url, body, 409, "other-key")
        self.assertEqual(CookingEvent.objects.count(), 1)
        lot.refresh_from_db()
        self.assertEqual(lot.quantity, 300)
        move = StockMovement.objects.get()
        self.assertEqual(move.source, MovementSource.COOKING)
        self.assertEqual(move.movement_type, MovementType.CONSUMPTION)
        self.assertEqual(move.quantity, 200)
        path = self.history(event["id"])
        self.assertEqual(self.client.get(path).json()["stock_update_status"], "applied")
        reverse = path + "stock/reverse/"
        undone = self.send(reverse, {"confirm": True}, key="undo")
        self.assertEqual(undone["stock_update_status"], "reversed")
        self.assertEqual(self.send(reverse, {"confirm": True}, key="undo"), undone)
        self.send(reverse, {"confirm": True}, 409, "again")
        lot.refresh_from_db()
        self.assertEqual(lot.quantity, 500)
        self.assertEqual(StockMovement.objects.count(), 2)
        move.refresh_from_db()
        self.assertEqual(move.new_quantity, 300)
        self.assertEqual(CookingStock.objects.get().movements.count(), 2)

    def test_fefo_shortage_and_safety(self):
        later = self.lot(1, "kg", 4)
        first = self.lot(100, days=1)
        self.lot(400, days=-1)
        self.lot(400, days=-1, expiration_type="best_before")
        self.lot(400, days=None, expiration_type="unknown", expiration_date_source="unknown")
        self.lot(None)
        self.lot(500, expiration_date_source="manual_estimate")
        self.lot(900, user=self.other)
        self.lot(500, unit="pinch")
        plan = self.send(self.cook("preview"), {"servings": 2})
        self.assertEqual([r["lot_id"] for r in plan["usage_plan"]], [str(first.pk), str(later.pk)])
        self.assertEqual([r["quantity"] for r in plan["usage_plan"]], ["100", "0.2"])
        self.assertTrue(plan["requires_review"])
        checked = self.send(self.cook("preview"), self.options(lot_ids=[str(later.pk)], quantity=1300))
        self.assertEqual(checked["ingredients"][0]["missing_quantity"], "300")
        self.assertEqual(len(checked["usage_plan"]), 1)
        self.assertEqual(self.client.post(self.cook("preview"), self.options(lot_ids=[str(self.lot(
            900, user=self.other).pk)]), format="json").status_code, 400)
        self.assertFalse(StockMovement.objects.exists())

    def test_history_only_and_once(self):
        lot = self.lot(500)
        original = self.send(self.url.replace("availability/", "cook/"), {"servings": 2}, 201)
        self.assertFalse(StockMovement.objects.exists())
        path = self.history(original["id"])
        confirm = self.confirmed({}, path + "stock/preview/")
        response = self.send(path + "stock/confirm/", confirm, key="attach")
        self.assertEqual(response["id"], original["id"])
        self.send(path + "stock/confirm/", confirm, 409, "second")
        self.assertEqual(CookingEvent.objects.count(), 1)
        self.assertEqual(self.client.patch(path, {"note": "Ok"}, format="json").status_code, 200)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.send(path + "stock/reverse/", {"confirm": True}, key="reverse")
        lot.refresh_from_db()
        self.assertEqual(lot.quantity, 500)

    def test_changed_preview_and_permissions(self):
        lot = self.lot(500)
        body = self.confirmed({"servings": 4})
        self.send(self.cook("confirm"), body, 400)
        self.send(self.cook("confirm"), dict(body, confirm=False), 400, "no")
        self.client.credentials()
        self.send(self.cook("preview"), {}, 401)
        self.login(self.other)
        self.send(self.cook("confirm"), body, 409, "foreign")
        self.login(self.user)
        lot.quantity = 120
        lot.save()
        self.send(self.cook("confirm"), body, 409, "changed")
        self.assertFalse(StockMovement.objects.exists())
        self.assertFalse(CookingEvent.objects.exists())

    def test_rollback(self):
        lots = [self.lot(150), self.lot(250)]
        payload = self.confirmed({})
        with patch("recipes.cooking_stock.CookingStock.objects.create", side_effect=RuntimeError("after debit")):
            with self.assertRaises(RuntimeError):
                self.send(self.cook("confirm"), payload, 201, "rollback")
        self.assertFalse(CookingEvent.objects.exists())
        self.assertFalse(StockMovement.objects.exists())
        for lot in lots:
            self.assertEqual(InventoryItem.objects.get(pk=lot.pk).quantity, lot.quantity)
        self.send(self.cook("confirm"), payload, 201, "rollback")


    def test_optional_servings_unit_skip_and_history_snapshot(self):
        first = self.lot(500)
        other = self.lot(600, ingredient=self.extra)
        self.recipe.ingredients.create(ingredient=self.extra, quantity=40, position=2, unit="g", optional=True)
        base = self.send(self.cook("preview"), {"servings": 1})
        self.assertEqual(base["ingredients"][0]["required_quantity"], "150")
        self.assertEqual(len(base["ingredients"]), 1)
        selection = dict(servings=4, optional_positions=[2], usage=[
            {"ingredient_id": self.food.pk, "skip": True},
            {"ingredient_id": self.extra.pk, "quantity": "0.2", "unit": "kg", "lot_ids": [str(other.pk)]},
        ])
        plan = self.send(self.cook("preview"), selection)
        self.assertEqual(plan["included_positions"], [1, 2])
        self.assertEqual([line["required_quantity"] for line in plan["ingredients"]], ["600", "80"])
        self.assertEqual([entry["quantity"] for entry in plan["usage_plan"]], ["200"])
        saved = self.send(self.cook("confirm"), self.confirmed(selection), 201, "prepare")
        self.recipe.ingredients.all().delete()
        self.recipe.is_active = False
        self.recipe.save()
        data = self.client.get(self.history(saved["id"])).json()
        self.assertEqual(data["stock_update"]["ingredients"][1]["actual_quantity"], "0.2")
        self.assertEqual(data["stock_update"]["servings"], 4)
        self.assertEqual(StockMovement.objects.get().lot_id, other.pk)
        first.refresh_from_db()
        self.assertEqual(first.quantity, 500)

    def test_reverse_conflicts_are_atomic(self):
        first = self.lot(100)
        second = self.lot(200)
        event = self.send(self.cook("confirm"), self.confirmed({}), 201, "prepare")
        url = self.history(event["id"]) + "stock/reverse/"
        self.login(self.other)
        self.send(url, {"confirm": True}, 404, "foreign")
        self.login(self.user)
        second.refresh_from_db()
        second.quantity = 100
        second.save()
        self.send(url, {"confirm": True}, 409, "changed")
        second.delete()
        self.send(url, {"confirm": True}, 409, "deleted")
        first.refresh_from_db()
        self.assertEqual(first.quantity, 0)
        self.assertEqual(StockMovement.objects.count(), 2)

    def test_reverse_expired_and_relabelled_lot(self):
        lot = self.lot(500)
        event = self.send(self.cook("confirm"), self.confirmed({}), 201, "debit")
        url = self.history(event["id"]) + "stock/reverse/"
        InventoryItem.objects.filter(pk=lot.pk).update(unit="kg")
        self.send(url, {"confirm": True}, 409, "unit")
        InventoryItem.objects.filter(pk=lot.pk).update(unit="g", expiration_date=timezone.localdate()-timedelta(days=1))
        self.send(url, {"confirm": True}, 409, "expired")
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_lot_reminders_and_no_queries_per_line(self):
        from inventory.models import Reminder
        from inventory.reminders import generate_for_user

        first = self.lot(300, days=1)
        generate_for_user(self.user)
        self.assertTrue(Reminder.objects.filter(item=first).exists())

        def measure():
            with CaptureQueriesContext(connection) as queries:
                self.send(self.cook("preview"), {})
            return len(queries)

        baseline = measure()
        for n in range(2, 13):
            food = Ingredient.objects.create(name=f"Ingredient {n}", slug=f"food-{n}")
            self.recipe.ingredients.create(position=n, ingredient=food, quantity=300, unit="g")
            self.lot(300, ingredient=food, days=1)
        self.assertEqual(measure(), baseline)
        generate_for_user(self.user)
        response = self.send(self.cook("confirm"), self.confirmed({}), 201, "many")
        self.assertFalse(Reminder.objects.filter(read_at=None).exists())
        self.assertEqual(StockMovement.objects.count(), 12)
        with CaptureQueriesContext(connection) as queries:
            result = self.client.get(ROOT + "cooking-history/").json()["results"]
        self.assertLessEqual(len(queries), 5)
        self.assertEqual(len(result[0]["stock_update"]["movements"]), 12)
        self.send(self.history(response["id"]) + "stock/reverse/", {"confirm": True}, key="restore")
        generate_for_user(self.user)
        self.assertTrue(Reminder.objects.filter(item=first, read_at=None).exists())

    def test_actual_validation_and_no_eligible_stock(self):
        self.lot(200, days=-1)
        for data in [self.options(quantity="-1"), self.options(quantity="0.0000001"),
                     self.options(skip=True, quantity=1), dict(usage=[dict(ingredient_id=self.extra.pk)]),
                     dict(servings=21), dict(optional_positions=[1]), {"user": str(self.other.pk)}]:
            self.send(self.cook("preview"), data, 400)
        self.send(self.cook("confirm"), self.confirmed({}), 400, "empty")
        self.assertFalse(CookingEvent.objects.exists())
        self.assertFalse(StockMovement.objects.exists())
        self.assertEqual(self.client.get(self.cook("preview")).status_code, 405)


    def test_duplicate_lines_act_as_one_and_ledger_uses_exact_lot_unit(self):
        self.recipe.ingredients.create(ingredient=self.food, quantity=200, position=2, unit="g")
        first = self.lot("0.150000", unit="kg", days=1)
        second = self.lot(400)
        data = self.confirmed({"servings": 2})
        receipt = self.send(self.cook("confirm"), data, 201, "mixed")
        self.assertEqual(len(receipt["stock_update"]["ingredients"]), 1)
        self.assertEqual(StockMovement.objects.count(), 2)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.quantity, second.quantity), (0, 50))
        self.assertEqual(self.client.get(ROOT + "statistics/").json()["total_cooked"], 1)
        self.send(self.history(receipt["id"]) + "stock/reverse/", {"confirm": True}, key="undo-two")
        self.assertEqual(self.client.get(ROOT + "statistics/").json()["total_cooked"], 1)
        self.assertEqual(StockMovement.objects.count(), 4)

    def test_stale_date_amount_and_auth_on_history(self):
        lot = self.lot(500)
        payload = self.confirmed(self.options(quantity="200"))
        self.send(self.cook("confirm"), dict(payload, **self.options(quantity="220")), 409, "changed")
        lot.expiration_date = timezone.localdate() - timedelta(days=1)
        lot.save()
        self.send(self.cook("confirm"), payload, 409, "date")
        self.assertFalse(StockMovement.objects.exists())
        saved = self.send(self.url.replace("availability/", "cook/"), {"servings": 2}, 201)
        path = self.history(saved["id"]) + "stock/"
        self.login(self.other)
        self.send(path + "preview/", {}, 404)
        self.send(path + "confirm/", payload, 404, "foreign-attach")
        self.send(path + "reverse/", {"confirm": True}, 404, "foreign-undo")
        self.assertFalse(StockMovement.objects.exists())

    def test_preview_expiry_and_exact_threshold(self):
        lot = self.lot("300.000001")
        data = self.confirmed({})
        with patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 1000):
            self.send(self.cook("confirm"), data, 409, "expired")
        self.assertFalse(StockMovement.objects.exists())
        self.send(self.cook("confirm"), data, 201, "fresh")
        lot.refresh_from_db()
        self.assertEqual(str(lot.quantity), "0.000001")

    def test_native_units_without_guessing(self):
        self.lot(1, unit="pinch")
        preview = self.send(self.cook("preview"), {})
        self.assertFalse(preview["can_confirm"])
        self.assertEqual(preview["ingredients"][0]["lots"][0]["excluded_reason"], "incompatible_unit")
        self.assertFalse(StockMovement.objects.exists())

class CookingConcurrency(CookingFixture, TransactionTestCase):
    client_class = APIClient

    def test_owner_lock_allows_concurrent_stock_foreign_keys(self):
        from .personal import lock_cooking_owner

        def child():
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout = '2s'")
                    lot = self.lot(100)
                    # Commit the deferred FK checks while the cooking lock is held.
                    with connection.cursor() as cursor:
                        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                    return lot.pk
            finally:
                connections.close_all()

        with transaction.atomic():
            lock_cooking_owner(self.user)
            with ThreadPoolExecutor(1) as pool:
                lot_id = pool.submit(child).result(timeout=8)
        self.assertTrue(InventoryItem.objects.filter(pk=lot_id, user=self.user).exists())

    def test_repeated_confirmation(self):
        self.lot(500)
        payload = self.confirmed({})
        replies = self.race([("cook", payload), ("cook", payload)])
        self.assertEqual(sorted(replies), [201, 201])
        self.assertEqual(InventoryItem.objects.get().quantity, 200)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(CookingEvent.objects.count(), 1)

    def race(self, requests):
        gate = Barrier(len(requests))

        def worker(pair):
            key, body = pair
            try:
                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.user)))
                gate.wait(timeout=10)
                return client.post(self.cook("confirm"), body, format="json",
                                   HTTP_IDEMPOTENCY_KEY=key).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(len(requests)) as pool:
            return list(pool.map(worker, requests))

    def test_two_events_one_balance(self):
        self.lot(500)
        payload = self.confirmed({})
        self.assertEqual(sorted(self.race([("first", payload), ("second", payload)])), [201, 409])
        self.assertEqual(InventoryItem.objects.get().quantity, 200)
        self.assertEqual(CookingEvent.objects.count(), 1)

    def test_shopping_transfer_and_manual_edit_race(self):
        from decimal import Decimal
        from inventory import stock
        from shopping.models import ShoppingItem, ShoppingList

        lot = self.lot(500)
        confirm = self.confirmed({})
        shopping = ShoppingList.objects.create(user=self.user, name="Groceries")
        item = ShoppingItem.objects.create(shopping_list=shopping, ingredient=self.food, unit="g",
                                           required_quantity=50, purchased_quantity=50)
        basket = dict(confirm=True, items=[dict(item_id=str(item.pk), quantity="50",
                      storage_location="pantry", purchased_date=timezone.localdate().isoformat())])
        gate = Barrier(3)

        def writer(action):
            try:
                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.user)}")
                gate.wait(timeout=10)
                if action == "manual":
                    stock.record(self.user, lot.pk, dict(movement_type=MovementType.PURCHASE, quantity=Decimal(20)))
                    return 200
                if action == "cook":
                    url, payload = self.cook("confirm"), confirm
                else:
                    url, payload = "/api/v1/shopping/lists/" + str(shopping.pk) + "/transfer/", basket
                return client.post(url, payload, format="json", HTTP_IDEMPOTENCY_KEY=action).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(3) as pool:
            cooking, manual, transfer = pool.map(writer, ["cook", "manual", "shopping"])
        self.assertIn(cooking, [201, 409])
        self.assertEqual((manual, transfer), (200, 200))
        total = sum(InventoryItem.objects.filter(user=self.user).values_list("quantity", flat=True))
        self.assertEqual(total, 570 - (300 if cooking == 201 else 0))
        self.assertEqual(StockMovement.objects.count(), 2 + int(cooking == 201))
        self.assertEqual(CookingEvent.objects.count(), int(cooking == 201))
