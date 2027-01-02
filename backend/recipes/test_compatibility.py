import csv
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from ingredients.management.commands.review_ingredients import REVIEW
from ingredients.models import Ingredient
from profiles.models import Allergy, DietaryPreferences
from .models import Recipe, RecipeInteraction
from .test_nutrition import facts


class CompatibilityTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        with REVIEW.open(encoding="utf-8") as stream:
            names = {r["key"]: r["description"] for r in csv.DictReader(stream)}
        for slug in ("egg", "tomato", "milk", "tofu", "salmon"):
            Ingredient.objects.create(name=names["demo:" + slug], slug=slug)
        for key in (171284, 174117, 170284, 169736, 171186, 171477):
            name = names[f"fdc:{key}"]
            food = Ingredient.objects.create(name=name, slug=str(key))
            facts(food, key, source_description=name, source_url=f"https://fdc.nal.usda.gov/food-details/{key}")
        call_command("review_ingredients")

    def setUp(self):
        self.user = get_user_model().objects.create_user("first@example.org")
        self.other = get_user_model().objects.create_user("second@example.org")
        self.p = DietaryPreferences.objects.create(user=self.user, diet_type="omnivore")
        self.recipe = Recipe.objects.create(name_en="Menemen", name_tr="Menemen", creator=self.user,
                                            prep_minutes=2, cook_minutes=5, difficulty="beginner")
        self.url = f"/api/v1/recipes/{self.recipe.pk}/compatibility/"
        self.login_as(self.user)

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(user)))

    def add(self, slug, optional=False):
        return self.recipe.ingredients.create(ingredient=Ingredient.objects.get(slug=slug),
            position=self.recipe.ingredients.count()+1, quantity=10, unit="g", optional=optional)

    def check_result(self, status, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200, response.content[:300])
        data = response.json()
        self.assertEqual(data["overall_status"], status)
        self.assertEqual(data["eligible_for_recommendation"], status == "compatible")
        return data

    def test_menemen_and_isolation(self):
        self.add("egg")
        self.add("tomato")
        self.p.diet_type = "vegan"
        self.p.save()
        self.check_result("incompatible")
        self.assertEqual(self.client.get(self.url + "?optional_positions=1").status_code, 400)
        self.login_as(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.recipe.is_system = True
        self.recipe.creator = None
        self.recipe.save()
        self.check_result("uncertain")
        DietaryPreferences.objects.create(user=self.other, diet_type="vegetarian")
        self.check_result("compatible")
        self.recipe.is_active = False
        self.recipe.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_pepper_tofu(self):
        self.add("tofu")
        self.p.allergies.add("soy")
        self.check_result("incompatible")

    def test_cooking_preview_allergy(self):
        from inventory.models import InventoryItem
        from profiles.models import KitchenPreferences

        self.p.allergies.add("milk")
        KitchenPreferences.objects.create(user=self.user, cooking_skill="beginner", equipment_known=True)
        line = self.add("171284")
        InventoryItem.objects.create(ingredient=line.ingredient, user=self.user, quantity=1000, unit="g",
                                     expiration_type="use_by", expiration_date_source="product_label",
                                     expiration_date=timezone.localdate() + timezone.timedelta(days=3))
        response = self.client.post(self.url.replace("compatibility/", "cook/preview/"), {}, format="json")
        self.assertEqual(response.status_code, 200, response.content[:300])
        self.assertEqual(response.json()["compatibility_status"], "incompatible")
        self.assertTrue(response.json()["restriction_reasons"])

    def test_availability_blocks_milk_despite_stock(self):
        from inventory.models import InventoryItem
        from profiles.models import KitchenPreferences

        self.p.allergies.add("milk")
        KitchenPreferences.objects.create(user=self.user, cooking_skill="beginner", equipment_known=True)
        line = self.add("171284")
        InventoryItem.objects.create(ingredient=line.ingredient, user=self.user, quantity=1000, unit="g",
                                     expiration_type="use_by", expiration_date_source="product_label",
                                     expiration_date=timezone.localdate() + timezone.timedelta(days=3))
        report = self.client.get(self.url.replace("compatibility/", "availability/")).json()
        self.assertEqual(report["date_eligible"]["availability_status"], "available")
        self.assertEqual(report["compatibility_status"], "incompatible")
        self.assertTrue(report["checks"]["allergy"])
        self.assertFalse(report["eligible_for_auto_recommendation"])

    def test_yogurt(self):
        self.add("171284")
        self.p.allergies.add("milk")
        self.check_result("incompatible")

    def test_lactose_free_milk(self):
        item = self.add("milk").ingredient.assessment
        item.flags = {"lactose": "lactose_free"}
        item.save()
        self.p.intolerances.add("lactose")
        self.check_result("compatible")
        self.p.allergies.add("milk")
        self.check_result("incompatible")

    def test_unknown_and_additional(self):
        self.add("174117")
        Allergy.objects.create(code="custom")
        self.p.allergies.add("custom")
        self.check_result("uncertain")
        self.p.allergies.set(["milk"])
        self.check_result("uncertain")

    def test_cereals_and_wheat_are_independent(self):
        self.add("170284")  # barley
        self.p.allergies.add("wheat")
        self.check_result("compatible")
        self.p.allergies.set(["gluten_cereals"])
        self.check_result("incompatible")
        self.p.allergies.clear()
        self.p.special_diets.create(code="gluten_free", mode="strict")
        self.check_result("incompatible")

    def test_pasta_and_wheat(self):
        self.add("169736")
        self.p.diet_type = "vegan"
        self.p.save()
        self.check_result("uncertain")
        for code in ("wheat", "gluten_cereals"):
            self.p.allergies.set([code])
            self.check_result("incompatible")

    def test_no_formula_no_trace_claim(self):
        item = self.add("171186").ingredient
        self.assertEqual(set(item.allergen_findings.values_list("status", flat=True)), {"unknown"})
        self.p.diet_type = "vegan"
        self.p.save()
        self.check_result("uncertain")
        self.add("milk")
        self.check_result("incompatible")

    def test_pescatarian(self):
        self.p.diet_type = "pescatarian"
        self.p.save()
        self.add("salmon")
        self.check_result("compatible")
        self.add("171477")
        self.check_result("incompatible")

    def test_optional_allergy_beats_preference(self):
        self.add("tomato")
        self.add("milk", True)
        self.p.special_diets.create(code="dairy_free", mode="preferred")
        self.p.allergies.add("milk")
        self.check_result("compatible")
        self.check_result("incompatible", optional_positions="2")
        self.check_result("incompatible", include_optional="true")

    def test_missing_or_unreviewed_evidence(self):
        food = self.add("tomato").ingredient
        self.p.allergies.add("milk")
        finding = food.allergen_findings.get(allergy_id="milk")
        finding.reviewed = False
        finding.save()
        self.check_result("uncertain")
        finding.delete()
        self.check_result("uncertain")

    def test_optional(self):
        self.add("tomato")
        self.add("milk", True)
        self.p.diet_type = "vegan"
        self.p.save()
        self.check_result("compatible")
        self.assertEqual(self.check_result("incompatible", include_optional="true")["suggested_optional_exclusions"], [2])
        self.check_result("incompatible", optional_positions="2")
        self.add("egg")
        self.check_result("incompatible")

    def test_favorite_excluded(self):
        line = self.add("tomato")
        self.p.ingredient_choices.create(ingredient=line.ingredient, kind="excluded")
        RecipeInteraction.objects.create(user=self.user, recipe=self.recipe, favorited_at=timezone.now())
        self.assertTrue(self.check_result("incompatible")["preferred_matches"])

    def test_never_blocks_recommendation_independently_of_compatibility(self):
        self.add("tomato")
        RecipeInteraction.objects.create(user=self.user, recipe=self.recipe, recommendation_preference="never")
        result = self.client.get(self.url).json()
        self.assertEqual(result["overall_status"], "compatible")
        self.assertFalse(result["eligible_for_recommendation"])

    def test_modes(self):
        self.add("milk")
        selection = self.p.special_diets.create(code="dairy_free", mode="preferred")
        self.assertEqual(self.check_result("compatible")["special_diet_results"][0]["status"], "incompatible")
        selection.mode = "strict"
        selection.save()
        self.check_result("incompatible")

    def test_religious_and_flexible(self):
        food = self.add("tomato").ingredient.assessment
        food.origin = "meat"
        food.flags = {"pork": "contains"}
        food.save()
        self.p.diet_type = "flexitarian"
        self.p.save()
        self.check_result("compatible")
        self.p.religious_restrictions.add("halal")
        self.check_result("incompatible")
        food.flags = {}
        food.save()
        self.check_result("uncertain")

    def test_nutrient_boundaries(self):
        from .compatibility import screen_nutrients
        data = {"per_serving_nutrition": {"energy_kcal": "100", "protein_g": "5"},
                "per_100g_nutrition": {"fat_g": "3"}}
        self.assertEqual(screen_nutrients("high_protein", data)[0], "compatible")
        self.assertEqual(screen_nutrients("low_fat", data)[0], "compatible")
        data["per_100g_nutrition"]["fat_g"] = None
        self.assertEqual(screen_nutrients("low_fat", data)[0], "uncertain")
        self.assertEqual(screen_nutrients("ketogenic", data)[0], "uncertain")

    def test_auth_catalog_queries(self):
        food = self.add("egg").ingredient
        url = f"/api/v1/ingredients/{food.pk}/allergens/"
        self.client.credentials()
        for path in (self.url, url):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.login_as(self.user)
        data = self.client.get(url, {"language": "tr"}).json()
        self.assertEqual(sum(a["is_group"] for a in data["allergens"]), 14)
        self.assertEqual(data["language"], "tr")
        self.assertTrue(data["references"])
        with CaptureQueriesContext(connection) as first:
            self.check_result("compatible")
        for _ in range(8):
            self.add("tomato")
        with CaptureQueriesContext(connection) as second:
            self.check_result("compatible")
        self.assertEqual(len(first), len(second))
