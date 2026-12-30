import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from django.core.cache import cache
from django.core.management import call_command
from django.test import LiveServerTestCase, override_settings
from django.utils import timezone


@override_settings(STATIC_URL="/static/")
class PhaseFourTests(LiveServerTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        call_command("seed_ingredients", stdout=StringIO())

    def request(self, path, method="GET", body=None, status=200, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        payload = json.dumps(body).encode() if body is not None else None
        req = Request(self.live_server_url + "/api/v1/" + path, payload, headers, method=method)
        try:
            response = urlopen(req, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            if isinstance(status, tuple):
                self.assertIn(response.status, status, f"{method} {path}")
                return response.status, json.load(response)
            self.assertEqual(response.status, status, f"{method} {path}")
            return None if status in (204, 403) else json.load(response)

    def account(self):
        login = dict(email=secrets.token_hex(8) + "@example.com", password=secrets.token_urlsafe(24))
        registration = dict(login, password_confirm=login["password"], first_name="Test", last_name="User")
        user = self.request("auth/register/", "POST", registration, 201)
        self.assertNotIn("password", user)
        tokens = self.request("auth/login/", "POST", login)
        self.assertEqual(self.request("auth/me/", token=tokens["access"]), user)
        return tokens

    def test_account_to_week_and_logout(self):
        owner, other = self.account(), self.account()
        n = "nutrition/"

        def api(path, method="GET", body=None, status=200):
            return self.request(path, method, body, status, owner["access"])

        def second(path, method="GET", body=None, status=200):
            return self.request(path, method, body, status, other["access"])

        for path in ("methods/", "references/", "references/mifflin-1990/", "macro-presets/",
                     "distribution-presets/"):
            public = self.request(n + path)
            self.assertEqual(public, api(n + path))
            self.assertNotIn(owner["user"]["email"], json.dumps(public))

        api(n + "energy/", status=404)
        profile = dict(birth_date=f"{timezone.localdate().year - 23}-01-01", height_cm=178,
                       current_weight_kg=85, target_weight_kg=75, goal="lose_weight",
                       sex="male", activity_level="light")
        api("profile/", "POST", profile, 201)
        ingredient = api("ingredients/")["results"][0]["id"]
        api("profile/dietary/", "POST", dict(diet_type="vegan", favorite_ingredients=[ingredient]), 201)
        api("profile/kitchen/", "POST", dict(cooking_skill="beginner", student_mode=True), 201)
        meals = ["breakfast", "lunch", "dinner"]
        api("profile/meal-schedule/", "PUT", [
            dict(position=i, meal_type=meal, scheduled_time=time)
            for i, (meal, time) in enumerate(zip(meals, ["08:00", "12:30", "19:00"]), 1)
        ])
        energy = api(n + "energy/")
        self.assertEqual(energy["resting_energy_kcal"], 1852.5)
        self.assertEqual(energy["activity_tdee_kcal"], 2547.1875)
        self.assertEqual(energy["dri_eer_kcal"], 3079.68)
        self.assertEqual(api(n + "targets/")["target_calories"], 2771.712)
        api("profile/", "PATCH", {"current_weight_kg": 81})
        self.assertEqual(api(n + "targets/")["target_calories"], 2717.928)
        self.assertEqual(api(n + "progress/")["display_progress_percentage"], 40)
        api(n + "settings/", "PATCH", dict(calorie_mode="manual", manual_calories=2400))
        api("profile/", "PATCH", dict(activity_level="active", default_servings=4))
        macros = api(n + "macros/")
        self.assertEqual([macros[k + "_grams"] for k in ("protein", "carbohydrate", "fat")], [120, 300, 80])
        self.assertEqual(macros["reconstructed_energy_kcal"], 2400)
        api(n + "meal-distribution/", "PUT", dict(mode="custom", meals=[
            dict(meal_type=name, percentage=p) for name, p in zip(meals, [20, 40, 40])
        ]))
        training = dict(training_days=[1, 3, 5], calorie_cycling_enabled=True, training_day_extra_kcal=200)
        api(n + "training-schedule/", "PUT", training)
        monday = "?date=2026-01-05"
        week = api(n + "weekly-plan/" + monday)
        self.assertEqual(week["planned_weekly_calories"], 16800)
        day = api(n + "daily-plan/" + monday)
        self.assertEqual(day, week["days"][0])
        self.assertEqual([m["target_calories"] for m in day["meals"]], [520, 1040, 1040])
        nutrients = n + "nutrients/targets/" + monday
        self.assertEqual(api(nutrients)["nutrients"]["free_sugars_g"]["value"], 65)
        api(n + "training-schedule/", "PUT", dict(training, training_days=[2, 3, 5]))
        self.assertEqual(api(nutrients)["nutrients"]["free_sugars_g"]["value"], 56.25)
        snapshot = api(n + "history/snapshot/", "POST", {})
        detail = n + "history/" + snapshot["id"] + "/"
        self.assertEqual(api(detail), snapshot)
        self.assertEqual(api(n + "analytics/weight/")["measurement_count"], 2)
        api("profile/", "PATCH", dict(goal="maintain", target_weight_kg=None))
        self.assertEqual(api(n + "goals/history/")["count"], 2)

        water = n + "hydration/entries/"
        api(n + "hydration/settings/", "PATCH", dict(daily_water_goal_ml=2500))
        body = dict(amount_ml=1330, client_request_id="retry")

        def submit(_):
            # Either request can win the race.
            return api(water, "POST", body, (200, 201))

        with ThreadPoolExecutor(max_workers=2) as pool:
            (created, first), (replayed, retry) = sorted(pool.map(submit, range(2)), key=lambda r: -r[0])
        self.assertEqual((created, replayed), (201, 200))
        self.assertEqual(first, retry)
        self.assertEqual(api(water)["count"], 1)
        self.assertEqual(api(n + "hydration/daily/")["display_progress_percentage"], 53.2)
        item = water + first["id"] + "/"
        second(item, "PATCH", {"amount_ml": 1}, 404)
        second(item, "DELETE", status=404)
        second(detail, status=404)
        second("profile/", "POST", dict(profile, user=owner["user"]["id"]), 400)
        for path in ("profile/", "profile/dietary/", "profile/kitchen/", n + "progress/",
                     n + "energy/", n + "targets/", n + "macros/", n + "meal-distribution/",
                     n + "daily-plan/", n + "weekly-plan/", nutrients, n + "nutrients/summary/",
                     n + "analytics/trend/"):
            second(path, status=404)
        for path in (water, n + "hydration/history/", n + "history/", n + "goals/history/"):
            self.assertEqual(second(path)["count"], 0)
        for path in ("profile/weight-history/", "profile/meal-schedule/"):
            self.assertEqual(second(path), [])
        self.assertEqual(second(n + "training-schedule/")["training_days"], [])
        self.assertEqual(second(n + "settings/")["calorie_mode"], "automatic")
        self.assertIsNone(second(n + "hydration/settings/")["daily_water_goal_ml"])
        self.assertIsNone(second(n + "hydration/daily/")["total_ml"])
        self.assertEqual(second(n + "analytics/weight/")["measurement_count"], 0)
        self.assertEqual(second(n + "analytics/charts/?metric=weight")["data_points"], [])
        refresh = {"refresh": owner["refresh"]}
        rotated = self.request("auth/refresh/", "POST", refresh)
        self.request("auth/refresh/", "POST", refresh, 401)
        refresh = {"refresh": rotated["refresh"]}
        second("auth/logout/", "POST", refresh, 403)
        self.request("auth/logout/", "POST", refresh, 204, rotated["access"])
        self.request("auth/refresh/", "POST", refresh, 401)
