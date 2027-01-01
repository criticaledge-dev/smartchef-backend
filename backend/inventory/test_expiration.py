from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone as tz
from io import StringIO
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, connections
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from ingredients.models import Ingredient
from nutrition.models import ScientificReference

from .expiration import REFERENCES, local_day, recommendation_candidates
from .models import InventoryItem, Reminder, ReminderPreference, StockMovement
from .reminders import generate_for_user
from .tests import ROOT, authenticated

PREFS = ROOT + "reminder-preferences/"
SOON = ROOT + "expiring/"
COUNTS = ROOT + "expiration-summary/"
INBOX = ROOT + "reminders/"


class ExpirationTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("date@example.org")
        self.guest = get_user_model().objects.create_user("another@example.org")
        self.client = authenticated(self.user)
        self.second = authenticated(self.guest)
        self.food = Ingredient.objects.create(name="Pear", slug="pear")
        self.today = timezone.localdate()

    def fields(self, days, **kwargs):
        return dict(ingredient_id=self.food.pk, quantity=2, unit="piece",
                    expiration_date=(self.today + timedelta(days=days)).isoformat() if days is not None else None,
                    expiration_type="use_by", expiration_date_source="product_label") | kwargs

    def add(self, days, **kwargs):
        response = self.client.post(ROOT, self.fields(days, **kwargs), format="json")
        self.assertEqual(response.status_code, 201, response.content[:200])
        return response.json()

    def modify(self, url, code=200, **attrs):
        response = self.client.patch(url, attrs, format="json")
        self.assertEqual(response.status_code, code, response.content[:200])
        return response.json()

    def rows(self, url, **query):
        response = self.client.get(url, query)
        self.assertEqual(response.status_code, 200, response.content[:230])
        return response.json()["results"]

    def test_boundaries_and_lot_order(self):
        for days, state in [(8, "upcoming"), (7, "expiring_soon"), (1, "expiring_soon"),
                            (0, "expires_today"), (3, "expiring_soon"), (-1, "expired"), (None, "unknown")]:
            row = self.add(days)
            self.assertEqual((row["days_remaining"], row["expiration_status"]), (days, state))
            self.assertIn("guarantee", row["expiration_warning"])
        self.assertEqual([r["days_remaining"] for r in self.rows(SOON)], [0, 1, 3, 7])
        self.assertEqual(len(self.rows(SOON, days=1)), 2)
        self.assertEqual(len(self.rows(SOON, days=0)), 1)
        self.assertEqual(len(self.rows(SOON, days=8)), 5)
        self.assertEqual(self.rows(SOON, expiration_status="expired")[0]["days_remaining"], -1)
        self.assertIsNone(self.rows(SOON, expiration_status="unknown")[0]["expiration_date"])
        counts = self.client.get(COUNTS).json()
        self.assertEqual([counts[k+"_count"] for k in ("expired", "expires_today", "expiring_soon",
                                                        "unknown", "upcoming")], [1, 1, 3, 1, 1])
        self.assertEqual(len(self.rows(ROOT, expiration_status="expiring_soon")), 3)
        self.assertEqual(len(set(r["id"] for r in self.rows(SOON))), 4)

    def test_no_implicit_date_or_wrong_food_metadata(self):
        response = self.client.post(ROOT, dict(ingredient_id=self.food.pk), format="json").json()
        self.assertIsNone(response["expiration_date"])
        self.assertFalse(response["eligible_for_auto_recommendation"])
        self.assertEqual(response["expiration_date_source"], "unknown")
        self.assertEqual(response["expiration_type"], "unknown")
        before = (self.today-timedelta(days=3)).isoformat()
        lot = self.add(1, purchased_date=before, opened_date=self.today.isoformat(),
                       manufacturer_storage_instructions="Keep chilled")
        path = ROOT + lot["id"] + "/"
        self.modify(path, 400, opened_date=(self.today-timedelta(days=5)).isoformat())
        self.modify(path, 400, purchased_date=(self.today+timedelta(days=1)).isoformat())
        self.modify(path, 400, expiration_type="safe")
        self.modify(path, 400, expiration_date_source="ocr")
        self.modify(path, 400, expiration_date="2025-02-29")
        self.modify(path, 400, manufacturer_storage_instructions="x"*2001)
        self.modify(path, 400, expiration_status="expired")
        # Already expired on purchase is representable. No inferred shelf life.
        updated = self.modify(path, expiration_date="2020-03-20")
        self.assertEqual(updated["expiration_date_source"], "unknown")
        self.assertEqual(updated["expiration_status"], "expired")
        self.assertEqual(updated["manufacturer_storage_instructions"], "Keep chilled")
        other = Ingredient.objects.create(name="Rice", slug="rice")
        moved = self.modify(path, ingredient_id=other.pk)
        self.assertIsNone(moved["expiration_date"])
        self.assertIsNone(moved["purchased_date"])
        self.assertEqual(moved["manufacturer_storage_instructions"], "")

    def test_labels_and_conservative_candidates(self):
        use = self.add(-1)
        quality = self.add(-2, expiration_type="best_before")
        unknown = self.add(None)
        for lot in (use, quality, unknown, self.add(-3, expiration_type="unknown"),
                    self.add(1, expiration_date_source="manual_estimate"), self.add(1, expiration_type="unknown")):
            self.assertFalse(lot["eligible_for_auto_recommendation"])
            self.assertTrue(lot["requires_review"])
        self.assertIn("Do not consume", use["expiration_warning"])
        self.assertIn("quality", quality["expiration_warning"])
        self.assertIn("TETT", self.rows(SOON, lang="tr", expiration_status="expired",
                                        expiration_type="best_before")[0]["expiration_warning"])
        self.assertEqual(ScientificReference.objects.filter(slug__in=REFERENCES).count(), 3)
        for slug in REFERENCES:
            self.assertEqual(self.client.get(f"/api/v1/nutrition/references/{slug}/").status_code, 200)
        near = self.add(1, expiration_type="best_before")
        label = self.add(1)
        self.assertEqual([str(x.pk) for x in recommendation_candidates(self.user, self.today)],
                         [label["id"], near["id"]])
        self.assertFalse(recommendation_candidates(self.guest, self.today).exists())

    def test_command_repeat_and_schedule(self):
        for n in (7, 3, 1, 0, 2, 10, -1, None):
            self.add(n)
        self.add(1, quantity=None)
        self.add(3, quantity=0)
        before = list(InventoryItem.objects.values())
        events = StockMovement.objects.count()
        for _ in range(2):
            call_command("generate_expiration_reminders", stdout=StringIO())
        self.assertCountEqual(Reminder.objects.values_list("days_before", flat=True), [7, 3, 1, 0, 1])
        self.assertEqual(self.client.get(COUNTS).json()["unread_reminder_count"], 5)
        self.assertEqual(self.client.get(COUNTS).json()["expiring_soon_count"], 5)
        self.assertEqual(self.client.get(INBOX+"?page_size=2&page=2").data["count"], 5)
        self.assertEqual(len(self.rows(INBOX, reminder_type="expires_today")), 1)
        self.assertEqual(list(InventoryItem.objects.values()), before)
        self.assertEqual(StockMovement.objects.count(), events)
        self.assertEqual(self.client.get(ROOT+"movements/?movement_type=waste").data["count"], 0)

    def test_preferences_reconcile(self):
        for n in (7, 3, 1, 0, 2, 10, -3):
            self.add(n)
        self.assertEqual(generate_for_user(self.user), (4, 0))
        changed = self.modify(PREFS, days_before=[2, 1, 2], same_day=False, notify_expired=True)
        self.assertEqual(changed["days_before"], [2, 1])
        self.assertEqual(Reminder.objects.count(), 1)
        self.assertEqual(generate_for_user(self.user), (2, 0))
        self.assertCountEqual([r["days_before"] for r in self.rows(INBOX)], [1, 2, -1])
        self.assertEqual(generate_for_user(self.user, instant=timezone.now() + timedelta(days=1))[0], 3)
        self.modify(PREFS, enabled=False)
        self.assertEqual(generate_for_user(self.user), (0, 0))
        self.assertFalse(Reminder.objects.exists())
        self.modify(PREFS, enabled=True, days_before=[0])
        self.assertEqual(generate_for_user(self.user)[0], 2)
        for data in ({"days_before": [-1]}, {"days_before": [366]}, {"timezone": "Wrong/Nowhere"},
                     {"days_before": [0], "same_day": False}, {"user_id": str(self.guest.pk)}):
            self.modify(PREFS, 400, **data)

    def test_lot_and_stock_changes(self):
        lot = self.add(1)
        path = ROOT + lot["id"] + "/"
        generate_for_user(self.user)
        self.modify(path, note="opened")
        self.assertEqual(Reminder.objects.count(), 1)
        self.modify(path, expiration_date=(self.today+timedelta(days=3)).isoformat())
        self.assertFalse(Reminder.objects.exists())
        self.assertEqual(StockMovement.objects.count(), 1)
        generate_for_user(self.user)
        self.modify(path, expiration_type="best_before")
        self.assertFalse(Reminder.objects.exists())
        generate_for_user(self.user)
        self.modify(path, expiration_date=None)
        self.assertFalse(Reminder.objects.exists())
        self.modify(path, expiration_date=self.today.isoformat())
        generate_for_user(self.user)
        waste = self.client.post(path + "movements/", dict(movement_type="waste", quantity=2), format="json")
        self.assertEqual(waste.status_code, 201)
        self.assertEqual(StockMovement.objects.count(), 2)
        self.assertFalse(Reminder.objects.exists())
        self.assertEqual(generate_for_user(self.user), (0, 0))
        self.assertEqual(self.client.get(SOON).data["count"], 0)
        self.modify(path, quantity=2)
        generate_for_user(self.user)
        self.assertEqual(Reminder.objects.count(), 1)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(generate_for_user(self.user), (0, 0))
        self.assertFalse(Reminder.objects.exists())

    def test_read_isolation_and_locale(self):
        self.add(3)
        generate_for_user(self.user)
        reminder = self.rows(INBOX, lang="tr")[0]
        self.assertIn("yaklaşıyor", reminder["title"])
        url = INBOX + reminder["id"] + "/"
        for path in (INBOX, PREFS, SOON, COUNTS):
            self.assertEqual(APIClient().get(path).status_code, 401)
        self.assertEqual(APIClient().patch(url).status_code, 401)
        self.assertEqual(self.second.get(INBOX).data["count"], 0)
        self.assertEqual(self.second.get(SOON).data["count"], 0)
        self.assertEqual(self.second.get(COUNTS).json()["unread_reminder_count"], 0)
        self.assertEqual(self.second.get(ROOT + reminder["inventory_item_id"] + "/").status_code, 404)
        self.assertEqual(self.second.patch(url, dict(is_read=True), format="json").status_code, 404)
        self.assertTrue(self.second.get(PREFS).json()["enabled"])
        self.modify(PREFS, days_before=[3])
        self.assertEqual(self.second.get(PREFS).json()["days_before"], [7, 3, 1])
        read = self.modify(url, is_read=True)
        self.assertTrue(read["is_read"])
        self.assertEqual(self.modify(url, is_read=True)["read_at"], read["read_at"])
        self.assertFalse(self.rows(INBOX, unread_only="true"))
        self.assertEqual(generate_for_user(self.user), (0, 0))
        self.assertFalse(self.modify(url, is_read=False)["is_read"])
        self.assertEqual(self.client.get(COUNTS).json()["unread_reminder_count"], 1)
        self.modify(url, user=str(self.guest.pk), code=400)
        for invalid in ("days=-1", "days=366", "days=2&days=3", "storage_location=roof", "expiration_type=no",
                        "expiration_status=x", "unread_only=true"):
            self.assertEqual(self.client.get(SOON+"?"+invalid).status_code, 400)

    def test_midnight_and_dst(self):
        self.modify(PREFS, timezone="Europe/Istanbul")
        self.second.patch(PREFS, {"timezone": "America/New_York"}, format="json")
        instant = datetime(2026, 3, 7, 21, tzinfo=tz.utc)
        day = date(2026, 3, 8)
        for uid in (self.user, self.guest):
            InventoryItem.objects.create(user=uid, ingredient=self.food, expiration_date=day)
        self.assertEqual(local_day(ReminderPreference.objects.get(user=self.user),
                                   instant - timedelta(microseconds=1)), day - timedelta(days=1))
        with patch("django.utils.timezone.now", return_value=instant):
            self.assertEqual(self.rows(SOON)[0]["days_remaining"], 0)
            self.assertEqual(self.second.get(SOON).json()["results"][0]["days_remaining"], 1)
        self.assertEqual(generate_for_user(self.user, instant=instant)[0], 1)
        self.assertEqual(generate_for_user(self.guest, instant=instant)[0], 1)
        self.assertEqual(Reminder.objects.get(user=self.user).days_before, 0)
        self.assertEqual(Reminder.objects.get(user=self.guest).days_before, 1)
        spring = datetime(2026, 3, 8, 7, tzinfo=tz.utc)
        self.assertEqual(generate_for_user(self.guest, instant=spring)[0], 1)
        self.assertEqual(generate_for_user(self.guest, instant=spring + timedelta(hours=1))[0], 0)
        self.assertEqual(Reminder.objects.filter(user=self.guest).count(), 1)

    def test_bulk_dates_and_rollback(self):
        data = {"items": [self.fields(1), self.fields(3, quantity=None)]}
        response = self.client.post(ROOT + "bulk/", data, format="json", HTTP_IDEMPOTENCY_KEY="dates")
        self.assertEqual(response.status_code, 201, response.content[:200])
        self.assertEqual([v["days_remaining"] for v in response.json()["items"]], [1, 3])
        generate_for_user(self.user)
        item = response.json()["items"][0]
        with patch("inventory.stock.invalidate", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.modify(ROOT + item["id"] + "/", quantity=0, expiration_date=None)
        self.assertEqual(Reminder.objects.count(), 2)
        self.assertEqual(StockMovement.objects.count(), 2)
        self.assertEqual(self.client.get(ROOT + item["id"] + "/").json(), item)
        data["items"][1]["expiration_date"] = "not-a-day"
        self.assertEqual(self.client.post(ROOT+"bulk/", data, format="json", HTTP_IDEMPOTENCY_KEY="other").status_code, 400)
        self.assertEqual(InventoryItem.objects.count(), 2)

    def test_constant_queries(self):
        self.add(7)
        paths = [ROOT, COUNTS, SOON, INBOX]

        def measure():
            generate_for_user(self.user)
            costs = []
            for path in paths:
                with CaptureQueriesContext(connection) as capture:
                    data = self.client.get(path + "?lang=tr&page_size=100")
                    self.assertEqual(data.status_code, 200)
                costs.append(len(capture))
            return costs

        baseline = measure()
        for k in range(20):
            food = Ingredient.objects.create(name=f"Food{k}", slug=f"food-{k}")
            self.client.post(ROOT, dict(self.fields(7), ingredient_id=food.pk), format="json")
        self.assertEqual(Reminder.objects.count(), 1)
        self.assertEqual(measure(), baseline)
        self.assertLessEqual(max(baseline), 5)
        self.assertEqual(Reminder.objects.count(), 21)


class ConcurrentGenerationTests(TransactionTestCase):
    def test_parallel_command(self):
        user = get_user_model().objects.create_user("concurrent@example.org")
        food = Ingredient.objects.create(name="Peach", slug="peach")
        InventoryItem.objects.create(user=user, ingredient=food, expiration_date=timezone.localdate())
        gate = Barrier(2)

        def generate(_):
            try:
                gate.wait(timeout=10)
                return generate_for_user(user)[0]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(generate, range(2)), [1, 0])
        self.assertEqual(Reminder.objects.count(), 1)
