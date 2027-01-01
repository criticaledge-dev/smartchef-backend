from decimal import Decimal as D
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.models import Ingredient, IngredientNutrition
from ingredients.nutrients import NUTRIENTS
from ingredients.usda import DATASET, SOURCE, VERSION
from nutrition.models import NutritionSettings, TrainingDay, TrainingSchedule
from profiles.models import UserProfile

from .models import CookingEvent, Recipe
from .samples import FOODS
from .nutrition import compare, recipe_nutrition


def facts(food, key, **values):
    return IngredientNutrition.objects.create(ingredient=food, source_food_id=str(key), source_name=SOURCE,
                                             dataset_type=DATASET, dataset_version=VERSION, **values)


class NutritionTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("chef@example.com")
        self.other = get_user_model().objects.create_user("guest@example.com")
        self.recipe = Recipe.objects.create(name_tr="Özel", name_en="Private", prep_minutes=4, cook_minutes=0,
                                            difficulty="beginner", creator=self.user)
        self.url = f"/api/v1/recipes/{self.recipe.pk}/nutrition/"
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.user)))

    def add(self, quantity, energy, protein=None, unit="g", optional=False):
        pos = self.recipe.ingredients.count() + 1
        food = Ingredient.objects.create(name=str(pos), slug=f"food-{pos}")
        facts(food, pos, energy_kcal=energy, protein_g=protein, vitamin_c_mg=0)
        return self.recipe.ingredients.create(ingredient=food, position=pos, unit=unit,
                                              quantity=D(quantity), optional=optional)

    def test_repeating_mass_matches_scaling(self):
        self.recipe.default_servings = 3
        self.recipe.save()
        self.add(100, 120)
        url = self.url.replace("/nutrition/", "/scale/")
        scaled = self.client.get(url, {"servings": 7}).json()
        nutrition = self.client.get(self.url, {"servings": 7}).json()
        self.assertEqual(scaled["total_grams"], nutrition["total_grams"])
        self.assertEqual(scaled["ingredients"][0]["scaled_grams"],
                         nutrition["ingredient_breakdown"][0]["scaled_grams"])

    def test_invalid_scaling_params(self):
        self.add(100, 120)
        for path in ("scale", "nutrition", "compatibility"):
            url = self.url.replace("/nutrition/", f"/{path}/")
            for query in ("serving=3", "lang=tr&language=en", "servings=2&servings=4"):
                self.assertEqual(self.client.get(url + "?" + query).status_code, 400)

    def test_single(self):
        self.add(250, 200, 10)
        data = self.client.get(self.url).json()
        self.assertEqual(data["total_nutrition"]["energy_kcal"], "500")
        self.assertEqual(data["total_nutrition"]["protein_g"], "25")
        self.assertEqual(data["per_100g_nutrition"]["protein_g"], "10")
        self.assertEqual(len(data["data_completeness"]), 24)
        self.assertEqual(data["total_nutrition"]["vitamin_c_mg"], "0")
        self.assertIsNone(data["daily_target_comparison"])
        self.assertEqual(data["data_completeness"]["vitamin_d_ug"]["status"], "unavailable")
        self.assertIsNone(data["known_subtotals"]["vitamin_d_ug"])

    def test_partial_and_scaling(self):
        self.recipe.default_servings = 2
        self.recipe.save()
        self.add(200, 150, 10)
        self.add(100, 200)
        data = recipe_nutrition(self.recipe, 2)
        self.assertEqual(data["total_nutrition"]["energy_kcal"], "500")
        self.assertEqual(data["per_serving_nutrition"]["energy_kcal"], "250")
        self.assertEqual(data["known_subtotals"]["protein_g"], "20")
        self.assertEqual(data["data_completeness"]["protein_g"]["status"], "partial")
        self.assertIsNone(data["total_nutrition"]["protein_g"])
        self.assertEqual(data["missing_data"]["protein_g"], [2])
        self.add(100, 100, optional=True)
        for n in (2, 4):
            result = recipe_nutrition(self.recipe, n, include_optional=True)
            self.assertEqual(result["total_nutrition"]["energy_kcal"], str(300 * n))
            self.assertEqual(result["per_serving_nutrition"]["energy_kcal"], "300")
        self.assertEqual(self.client.get(self.url + "?optional_positions=3").json()["total_nutrition"]["energy_kcal"],
                         "600")
        self.assertEqual(self.client.get(self.url + "?include_optional=true").json()["total_grams"], "400")
        self.add(1, 200, unit="pinch")
        result = recipe_nutrition(self.recipe, 2)
        self.assertIsNone(result["total_grams"])
        self.assertIsNone(result["per_100g_nutrition"]["energy_kcal"])
        self.assertEqual(result["missing_grams"], [4])
        self.assertEqual(result["known_subtotals"]["energy_kcal"], "500")
        self.assertFalse(CookingEvent.objects.exists())

    def test_unknown_source_and_optional_only(self):
        item = self.add(100, 100, optional=True)
        self.assertEqual(self.client.get(self.url).status_code, 400)
        item.ingredient.nutrition.delete()
        result = self.client.get(self.url + "?include_optional=true").json()
        self.assertIsNone(result["total_nutrition"]["energy_kcal"])
        self.assertEqual(result["total_grams"], "100")
        self.assertEqual(result["data_completeness"]["energy_kcal"]["status"], "unavailable")
        self.assertIsNone(result["ingredient_breakdown"][0]["source"])
        for params in ("include_optional=true&optional_positions=1", "optional_positions=1,1",
                       "optional_positions=2", "optional_positions=1,", "unit_system=other"):
            self.assertEqual(self.client.get(self.url + "?" + params).status_code, 400)

    def test_targets_and_dates(self):
        self.add(250, 200, 10)
        UserProfile.objects.create(user=self.user, birth_date="1999-01-01", height_cm=178, current_weight_kg=76,
                                   sex="male", activity_level="light", goal="maintain", default_servings=5)
        NutritionSettings.objects.create(user=self.user, calorie_mode="manual", manual_calories=2000)
        url = self.url + "?date=2026-12-30&meal_type=lunch"
        result = self.client.get(url).json()
        self.assertEqual(result["servings"], 5)
        daily = result["daily_target_comparison"]
        self.assertEqual(daily["energy_kcal"]["percentage"], "25")
        interval = daily["protein_g"]["daily_energy_range"]
        self.assertEqual((interval["lower"], interval["upper"], interval["serving_percentage"]), (10, 35, "5"))
        self.assertIsNone(daily["fat_g"]["percentage"])
        self.assertEqual(daily["sodium_mg"]["comparison"], "strict_maximum")
        self.assertEqual(daily["dietary_fiber_g"]["comparison"], "minimum")
        self.assertEqual(D(result["meal_target_comparison"]["energy_kcal"]["target"]), 700)
        schedule = TrainingSchedule.objects.create(user=self.user, calorie_cycling_enabled=True,
                                                    training_day_extra_kcal=200)
        TrainingDay.objects.create(schedule=schedule, weekday=3)
        training = self.client.get(url).json()
        self.assertEqual(training["day_type"], "training")
        self.assertEqual(D(training["daily_target_comparison"]["energy_kcal"]["target"]), 2200)
        self.assertEqual(self.client.get(self.url + "?date=2026-12-31").json()["day_type"], "rest")
        self.recipe.creator = None
        self.recipe.is_system = True
        self.recipe.save()
        self.client.force_authenticate(self.other)
        self.assertIsNone(self.client.get(url).json()["daily_target_comparison"])
        for boundary in (0, None):
            target = dict(value=boundary, unit="g", comparison="target")
            self.assertIsNone(compare({"x": "1"}, {"x": target})["x"]["percentage"])

    def test_permissions_queries_and_precision(self):
        self.add("0.000001", "0.000001")
        self.recipe.default_servings = 3
        self.recipe.save()
        self.assertEqual(self.client_class().get(self.url).status_code, 401)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_authenticate(self.user)
        for bad in ("servings=0", "servings=2.5", "servings=21", "include_optional=1", "optional_positions=1",
                    "optional_positions=-1", "meal_type=invalid", "date=2026-02-30", "date=1&date=2", "user_id=x"):
            self.assertEqual(self.client.get(self.url + "?" + bad).status_code, 400)
        with self.assertNumQueries(4):
            result = self.client.get(self.url + "?servings=6").json()
        self.assertEqual(result["total_nutrition"]["energy_kcal"], "0.00000000000002")
        for _ in range(8):
            self.add(100, 1)
        with self.assertNumQueries(4):
            self.assertEqual(self.client.get(self.url + "?servings=6").status_code, 200)
        self.recipe.is_active = False
        self.recipe.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_archive_examples(self):
        # Independent SR Legacy food_nutrient.csv columns 1008,1003,1005,1004, per 100 grams.
        table = {
            167747: "22 .35 6.9 .24", 168878: "130 2.69 28.17 .28", 169230: "149 6.36 33.06 .5",
            170000: "40 1.1 9.34 .1", 170393: "41 .93 9.58 .24", 170457: "18 .88 3.89 .2",
            171186: "93 1.93 19.16 .93", 171287: "143 12.56 .72 9.51", 171329: "282 14.14 53.99 12.89",
            171413: "884 0 0 100", 172475: "144 17.27 2.78 8.72", 173468: "0 0 0 0",
            174158: "0 0 0 0", 174284: "358 23.91 63.1 2.17",
        }
        fields = ("energy_kcal", "protein_g", "carbohydrate_g", "fat_g")
        for key, ref in FOODS.items():
            food = Ingredient.objects.create(name=key, slug=key)
            if isinstance(ref, int):
                facts(food, ref, **dict(zip(fields, map(D, table.get(ref, "").split()))))
        call_command("seed_recipes", stdout=StringIO())
        examples = {
            "Menemen": {170457: 350, 170000: 60, 171413: 12, 171329: 2, 171287: 200},
            "Pepper Tofu": {172475: 360, 171413: 12, 168878: 320, 169230: 6, 171329: 3, 171186: 12, 174158: 30},
            "Red Lentil Soup": {174284: 130, 170393: 80, 170000: 60, 174158: 750, 171413: 10, 167747: 15, 173468: 2},
        }
        for name, amounts in examples.items():
            recipe = Recipe.objects.get(name_en=name)
            reply = self.client.get(f"/api/v1/recipes/{recipe.pk}/nutrition/?servings=3").json()
            for index, key in enumerate(fields):
                expected = sum(grams * D(table[fdc].split()[index]) for fdc, grams in amounts.items()) / 200
                self.assertEqual(D(reply["per_serving_nutrition"][key]), expected, (name, key))
