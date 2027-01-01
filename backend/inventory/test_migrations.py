from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from ingredients.models import Ingredient


class OpeningBalanceTests(TransactionTestCase):
    def test_existing_lots_are_snapshots_not_purchases(self):
        initial = [("inventory", "0001_initial")]
        current = [("inventory", "0002_stock_history")]
        executor = MigrationExecutor(connection)
        executor.migrate(initial)
        self.addCleanup(self.restore_schema)
        Item = executor.loader.project_state(initial).apps.get_model("inventory", "InventoryItem")
        user = get_user_model().objects.create_user("snapshot@example.org")
        food = Ingredient.objects.create(name="Oats", slug="oats")
        amounts = (None, Decimal(0), Decimal("7.001250"))
        lots = [Item.objects.create(user_id=user.pk, ingredient_id=food.pk, quantity=amount, unit="g")
                for amount in amounts]

        executor = MigrationExecutor(connection)
        executor.migrate(current)
        apps = executor.loader.project_state(current).apps
        rows = apps.get_model("inventory", "StockMovement").objects.all()
        self.assertEqual(rows.count(), len(lots))
        for lot in lots:
            event = rows.get(lot_id=lot.pk)
            self.assertEqual(event.movement_type, "initial")
            self.assertIsNone(event.previous_quantity)
            self.assertEqual((event.item_id, event.user_id, event.ingredient_id), (lot.pk, user.pk, food.pk))
            self.assertEqual((event.new_quantity, event.new_unit), (lot.quantity, lot.unit))
            self.assertEqual(event.conversion["type"], "opening_snapshot")

    def restore_schema(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
