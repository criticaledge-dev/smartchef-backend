from io import StringIO
from unicodedata import normalize as unicode_form

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase

from profiles.models import DietaryPreferences, IngredientPreference

from .importer import import_usda
from .localization import CATEGORIES, STATES_TR, normalize
from .models import STATES, Ingredient, IngredientAlias, IngredientCategory, IngredientNutrition, IngredientTranslation
from .tests import ROOT, archive

AUTO = ROOT + "autocomplete/"


def command(action, *args):
    output = StringIO()
    call_command("ingredient_translations", action, *args, stdout=output)
    return output.getvalue()


class LocalizationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("catalog@example.com")
        call_command("seed_ingredients", stdout=StringIO())
        cls.tomato = Ingredient.objects.get(slug="tomato")
        cls.path = ROOT + str(cls.tomato.pk) + "/"

    def setUp(self):
        self.client.force_authenticate(self.user)

    def test_normalization(self):
        for raw, key in (("TAVUK GÖĞSÜ", "tavuk gogsu"), ("Kırmızı Mercimek", "kirmizi mercimek"),
                         ("YOĞURT", "yogurt"), ("Soğan", "sogan"), ("ıiİI", "iiii"),
                         (" ÇİĞ—  tavuk’s ", "cig tavuk s"), ("tavuk-göğsü", "tavuk gogsu")):
            self.assertEqual(normalize(raw), key)
            self.assertEqual(normalize(unicode_form("NFD", raw)), key)

    def test_import_and_retention(self):
        import_usda(archive())
        prefs = DietaryPreferences.objects.create(user=self.user, diet_type="vegan")
        choice = IngredientPreference.objects.create(preferences=prefs, ingredient=self.tomato, kind="favorite")
        foods = list(Ingredient.objects.values())
        nutrients = list(IngredientNutrition.objects.order_by("pk").values())
        self.assertIn("created=44", command("import", "--dry-run"))
        self.assertFalse(IngredientTranslation.objects.exists())
        self.assertFalse(IngredientAlias.objects.exists())
        command("import")
        self.assertIn("created=0 updated=0 aliases=0", command("import"))
        self.assertIn("tr: 22/22", command("coverage"))
        self.assertIn("tr missing=0", command("missing"))
        self.assertIn("duplicate groups=0", command("duplicates"))
        self.assertEqual(foods, list(Ingredient.objects.values()))
        self.assertEqual(nutrients, list(IngredientNutrition.objects.order_by("pk").values()))
        choice.refresh_from_db()
        self.assertEqual(choice.ingredient_id, self.tomato.pk)
        rice = self.client.get(ROOT, dict(lang="tr", search="pirinç", has_nutrition=True)).json()
        self.assertEqual(rice["count"], 2)
        self.assertEqual({r["localized_preparation_state"] for r in rice["results"]}, {"Çiğ", "Pişmiş"})
        legacy = self.client.get(ROOT, {"search": "rice raw"}).json()["results"]
        self.assertEqual(len(legacy), 1)
        self.assertIn("raw", legacy[0]["name"])

    def test_protection_and_rebuild(self):
        self.assertIn("tomato", command("missing"))
        command("import")
        row = self.tomato.translations.get(language_code="tr")
        row.display_name, row.verification_status = "Manav domatesi", "verified"
        row.save()
        self.tomato.translations.update(normalized_name="old")
        self.tomato.aliases.filter(language_code="tr").update(normalized_alias="old")
        command("import")
        command("rebuild", "--dry-run")
        row.refresh_from_db()
        self.assertEqual(row.normalized_name, "old")
        command("rebuild")
        row.refresh_from_db()
        self.assertEqual(row.normalized_name, "manav domatesi")
        self.assertEqual(self.tomato.aliases.get(language_code="tr").normalized_alias, "kirmizi domates")
        with self.assertRaises(IntegrityError), transaction.atomic():
            IngredientAlias.objects.create(ingredient=self.tomato, language_code="tr", alias="KIRMIZI-DOMATES")
        with self.assertRaises(IntegrityError), transaction.atomic():
            IngredientTranslation.objects.create(ingredient=self.tomato, language_code="tr", display_name="Other")

    def test_language_and_legacy(self):
        self.assertEqual(set(self.client.get(ROOT).json()["results"][0]), {"id", "name", "slug"})
        missing = self.client.get(self.path, {"lang": "tr"}).json()
        self.assertFalse(missing["translation_available"])
        self.assertEqual(missing["display_language"], "en")
        self.assertEqual(missing["display_name"], "Tomato")
        command("import")
        headers = {"HTTP_ACCEPT_LANGUAGE": "de, tr-TR;q=0.9, en;q=0.2"}
        data = self.client.get(self.path, **headers).json()
        self.assertEqual(data["name"], "Tomato")
        self.assertEqual(data["display_name"], "Domates")
        self.assertEqual(data["localized_category"], "Sebzeler")
        self.assertEqual(data["localized_preparation_state"], "Belirtilmemiş")
        for lang in ("en-US", "fr"):
            en = self.client.get(self.path, {"lang": lang}, **headers).json()
            self.assertEqual(en["display_name"], "Tomato")
        self.assertEqual(len(self.client.get(self.path + "translations/").json()), 2)
        self.assertEqual(set(STATES), set(STATES_TR))
        self.assertEqual(set(IngredientCategory.objects.values_list("slug", flat=True)), set(CATEGORIES))
        cats = self.client.get(ROOT + "categories/", {"lang": "tr-TR"}).json()
        self.assertEqual({c["display_name"] for c in cats}, set(CATEGORIES.values()))

    def test_ranking_and_queries(self):
        command("import")
        for slug, name in (("red", "Kırmızı"), ("soup", "Domates çorbası"), ("green", "Yeşil domates"),
                           ("typo", "D mates"), ("fat", "Domuz yağı")):
            food = Ingredient.objects.create(name=slug, slug=slug)
            food.translations.create(display_name=name, language_code="tr")
        food = Ingredient.objects.get(slug="red")
        food.aliases.create(alias="Domates", language_code="tr")
        food.aliases.create(alias="domates", language_code="en")
        self.tomato.aliases.create(alias="Domates", language_code="tr")
        with self.assertNumQueries(2):
            results = self.client.get(ROOT, dict(search="DOMATES", lang="tr")).json()["results"]
        self.assertEqual([r["match_type"] for r in results], ["exact", "alias", "prefix", "partial", "fuzzy"])
        self.assertEqual(len({r["id"] for r in results}), 5)
        with self.assertNumQueries(1):
            first = self.client.get(AUTO, dict(q="dom", lang="tr")).json()[0]
        self.assertEqual(first["display_name"], "Domates")
        self.assertFalse(first["has_nutrition"])
        self.assertEqual(self.client.get(AUTO, {"q": "tavuk gogsu"}).json()[0]["original_name"], "Chicken breast")
        self.assertEqual(self.client.get(AUTO, {"q": "kirmizi domates"}).json()[0]["match_type"], "alias")
        self.assertEqual(self.client.get(AUTO, {"q": "chickpeas"}).json()[0]["original_name"], "Chickpeas")

    def test_limits_and_pagination(self):
        Ingredient.objects.bulk_create([Ingredient(name=f"Grain {i}", slug=f"grain-{i}") for i in range(24)])
        for params in ({}, {"q": "x"}, {"q": "-a-"}, {"q": "gr", "limit": 0}):
            self.assertEqual(self.client.get(AUTO, params).status_code, 400)
        self.assertEqual(len(self.client.get(AUTO, {"q": "gr"}).json()), 10)
        self.assertEqual(len(self.client.get(AUTO, {"q": "gr", "limit": 21}).json()), 20)
        pages = [self.client.get(ROOT, dict(search="grain", page=p)).json()["results"] for p in (1, 2, 3)]
        self.assertEqual(len({r["id"] for page in pages for r in page}), 24)

    def test_inactive_and_auth(self):
        command("import")
        self.tomato.aliases.create(alias="hidden key", language_code="en", is_active=False)
        self.assertEqual(self.client.get(AUTO, {"q": "hidden key"}).json(), [])
        Ingredient.objects.filter(pk=self.tomato.pk).update(is_active=False)
        self.assertEqual(self.client.get(AUTO, {"q": "domates"}).json(), [])
        self.assertEqual(self.client.get(self.path + "translations/").status_code, 404)
        self.client = self.client_class()
        for path in (ROOT, AUTO, ROOT + "categories/", self.path, self.path + "translations/"):
            self.assertEqual(self.client.get(path).status_code, 401)
