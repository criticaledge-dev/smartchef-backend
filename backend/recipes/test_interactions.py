from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import connections, IntegrityError, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import CookingEvent, Recipe, RecipeInteraction

ROOT = "/api/v1/recipes/"
HISTORY = ROOT + "cooking-history/"
STATS = ROOT + "statistics/"
FAV = ROOT + "favorites/"


def system():
    return Recipe.objects.create(name_tr="Çorba", name_en="Soup", is_system=True,
                                 difficulty="beginner", prep_minutes=3, cook_minutes=10)


def client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(user)))
    return client


class PersonalTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("a@example.com")
        self.other = get_user_model().objects.create_user("b@example.com")
        self.client = client_for(self.user)
        self.second = client_for(self.other)
        self.recipe = system()
        self.path = ROOT + str(self.recipe.pk) + "/"

    def put(self, action, **data):
        return self.client.put(self.path + action + "/", data, format="json")

    def cook(self, **kwargs):
        return self.client.post(self.path + "cook/", {"servings": 2, **kwargs}, format="json")

    def test_jwt_private_and_inactive(self):
        anon = APIClient()
        for url in [STATS, HISTORY, FAV, self.path + "cook/", HISTORY + str(self.recipe.pk) + "/"] + [
                self.path + a + "/" for a in ("note", "favorite", "rating", "preference")]:
            self.assertEqual(anon.get(url).status_code, 401)
        self.recipe.is_system = False
        self.recipe.creator = self.user
        self.recipe.save()
        self.assertEqual(self.put("favorite").status_code, 200)
        for change in (dict(is_active=True), dict(is_active=False)):
            Recipe.objects.filter(pk=self.recipe.pk).update(**change)
            client = self.second if change["is_active"] else self.client
            for a in ("favorite", "rating", "note", "preference"):
                self.assertEqual(client.put(self.path + a + "/", {}, format="json").status_code, 404)
            self.assertEqual(client.post(self.path + "cook/", {"servings": 1}).status_code, 404)

    def test_favorite_http_contract(self):
        url = self.path + "favorite/"
        for method in ("put", "post"):
            response = getattr(self.client, method)(url.rstrip("/"), {}, format="json", follow=False)
            self.assertEqual(response.status_code, 301)
            self.assertEqual(response["Location"], url)
        rejected = self.client.post(url, {}, format="json")
        self.assertEqual(rejected.status_code, 405)
        self.assertEqual(set(rejected["Allow"].split(", ")), {"GET", "PUT", "DELETE", "HEAD", "OPTIONS"})
        self.assertFalse(RecipeInteraction.objects.exists())
        self.assertEqual(self.client.put(url, {}, format="json").status_code, 200)

    def test_notes(self):
        self.assertEqual(self.put("note", note="a" * 2001).status_code, 400)
        original = self.put("note", note="a" * 2000).json()
        result = self.put("note", note="personal").json()
        self.assertEqual(original["created_at"], result["created_at"])
        self.assertGreaterEqual(result["updated_at"], result["created_at"])
        url = self.path + "note/"
        self.assertEqual(self.second.get(url).status_code, 404)
        self.second.delete(url)
        self.assertEqual(self.client.get(url).json()["note"], "personal")
        self.assertNotIn("personal", self.second.get(self.path).content.decode())
        self.client.delete(url)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_independent_and_aggregates(self):
        for invalid in (True, "4", 2.5, 0, 6, None):
            self.assertEqual(self.put("rating", rating=invalid).status_code, 400)
        self.assertIsNone(self.client.get(self.path).json()["average_rating"])
        first = self.put("favorite").json()
        self.assertEqual(self.put("favorite").json(), first)
        self.assertEqual(self.put("rating", rating=1).status_code, 200)
        self.put("rating", rating=5)
        self.second.put(self.path + "rating/", {"rating": 2}, format="json")
        self.second.put(self.path + "favorite/")
        self.second.post(self.path + "cook/", {"servings": 2})
        for pref in ("normal", "more", "less", "never"):
            self.assertEqual(self.put("preference", recommendation_preference=pref).status_code, 200)
        for _ in range(3):
            self.assertEqual(self.cook().status_code, 201)
        for row in (self.client.get(self.path).json(), self.client.get(ROOT).json()["results"][0]):
            self.assertEqual((row["my_rating"], row["average_rating"], row["rating_count"]), (5, 3.5, 2))
            self.assertEqual(row["times_cooked"], 3)
            self.assertTrue(row["last_cooked_at"])
            self.assertTrue(row["is_favorite"])
            self.assertEqual(row["recommendation_preference"], "never")
        self.assertEqual(self.second.get(self.path).json()["times_cooked"], 1)
        for _ in range(2):
            self.client.delete(self.path + "favorite/")
        self.client.delete(self.path + "rating/")
        data = self.client.get(self.path).json()
        self.assertEqual(data["average_rating"], 2)
        self.assertIsNone(data["my_rating"])
        self.assertEqual(data["recommendation_preference"], "never")
        self.assertFalse(data["is_favorite"])
        self.assertEqual(self.second.get(FAV).json()["count"], 1)

    def test_replay_snapshot_and_isolation(self):
        url = self.path + "cook/"
        headers = {"HTTP_IDEMPOTENCY_KEY": "first"}
        body = dict(servings=2, meal_type="lunch", actual_minutes=18, note="mine")
        event = self.client.post(url, body, format="json", **headers)
        self.assertEqual(event.status_code, 201, event.data)
        self.assertEqual(self.client.post(url, body, format="json", **headers).json(), event.json())
        self.assertEqual(self.client.post(url, {"servings": 1}, format="json", **headers).status_code, 409)
        self.assertEqual(self.second.get(HISTORY).json()["count"], 0)
        path = HISTORY + event.json()["id"] + "/"
        for method in ("get", "patch", "delete"):
            self.assertEqual(getattr(self.second, method)(path).status_code, 404)
        self.recipe.name_tr = "Yeni"
        self.recipe.is_active = False
        self.recipe.save()
        self.assertEqual(self.client.get(path + "?lang=tr").json()["name"], "Çorba")
        self.assertEqual(self.client.patch(path, {"snapshot": {}}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"servings": 4}, format="json").json()["servings"], 4)
        self.assertEqual(self.client.get(STATS).json()["total_cooked"], 1)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.get(HISTORY).json()["count"], 0)

    def test_bounds_and_stats(self):
        for bad in (dict(servings=0), dict(actual_minutes=-1), dict(meal_type="invalid"),
                    dict(user=str(self.other.pk)), dict(cooked_at=(timezone.now() + timedelta(days=1)).isoformat())):
            self.assertEqual(self.cook(**bad).status_code, 400)
        self.put("favorite")
        self.put("rating", rating=5)
        for days in (0, 6, 7, 29, 30):
            stamp = datetime.combine(timezone.localdate() - timedelta(days=days), time.min)
            self.assertEqual(self.cook(cooked_at=timezone.make_aware(stamp).isoformat()).status_code, 201)
        stats = self.client.get(STATS).json()
        self.assertEqual([stats[k] for k in ("total_favorites", "total_ratings", "total_cooked",
                                             "unique_recipes", "last_7_days", "last_30_days")], [1, 1, 5, 1, 2, 4])
        self.assertEqual(stats["most_cooked"][0]["times_cooked"], 5)
        self.assertEqual(stats["highest_rated"][0]["my_rating"], 5)
        self.assertEqual(stats["recent"][0]["cooked_at"], stats["most_cooked"][0]["last_cooked_at"])
        self.assertEqual(self.second.get(STATS).json()["total_cooked"], 0)

    def test_pagination_queries_and_constraints(self):
        for i in range(12):
            RecipeInteraction.objects.create(user=self.user, recipe=system(), favorited_at=timezone.now())
        self.client.force_authenticate(self.user)
        with self.assertNumQueries(3):
            data = self.client.get(FAV + "?lang=tr").json()
        self.assertEqual(data["count"], 12)
        self.assertEqual(data["results"][0]["name"], "Çorba")
        self.assertTrue(data["results"][0]["added_at"])
        self.assertEqual(len(self.client.get(FAV + "?page=2").data["results"]), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            RecipeInteraction.objects.update(rating=7)


class RaceTests(TransactionTestCase):
    def test_retry(self):
        user = get_user_model().objects.create_user("race@example.com")
        path = ROOT + str(system().pk) + "/"
        gate = Barrier(2)

        def send(_):
            try:
                client = client_for(user)
                gate.wait(timeout=10)
                client.put(path + "favorite/")
                return client.post(path + "cook/", {"servings": 2}, format="json",
                                   HTTP_IDEMPOTENCY_KEY="race").status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(send, range(2))), [201, 200])
        self.assertEqual(RecipeInteraction.objects.count(), 1)
        self.assertEqual(CookingEvent.objects.count(), 1)
