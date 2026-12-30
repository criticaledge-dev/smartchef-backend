"""Offline SR Legacy CSV archive reader. No network or database access."""
import csv
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from io import TextIOWrapper
from itertools import zip_longest
from zipfile import ZipFile

SOURCE = "USDA FoodData Central"
VERSION = "2018-04"
DATASET = "sr_legacy_food"
ARCHIVE = f"FoodData_Central_{DATASET}_csv_{VERSION}.zip"

# FDC nutrient IDs, not the older nutrient_nbr codes.
ENERGY = ("1008", "2048", "2047")
MAPPING = {
    "1008": "energy_kcal",
    "1003": "protein_g",
    "1005": "carbohydrate_g",
    "1004": "fat_g",
    "1079": "dietary_fiber_g",
    "2000": "total_sugars_g",
    "1235": "added_sugars_g",
    "1258": "saturated_fat_g",
    "1093": "sodium_mg",
    "1092": "potassium_mg",
    "1087": "calcium_mg",
    "1089": "iron_mg",
    "1090": "magnesium_mg",
    "1091": "phosphorus_mg",
    "1095": "zinc_mg",
    "1106": "vitamin_a_ug",
    "1162": "vitamin_c_mg",
    "1114": "vitamin_d_ug",
    "1109": "vitamin_e_mg",
    "1175": "vitamin_b6_mg",
    "1178": "vitamin_b12_ug",
    "1177": "folate_ug",
    "1253": "cholesterol_mg",
    "1051": "water_g",
    "2048": "energy_kcal",
    "2047": "energy_kcal",
}
MASS = {"g": Decimal(1), "mg": Decimal("0.001"), "ug": Decimal("0.000001")}
GROUPS = {
    "1": "dairy", "2": "herbs_and_spices", "4": "oils_and_fats", "5": "poultry",
    "6": "sauces_and_condiments", "7": "meat", "8": "grains", "9": "fruits",
    "10": "meat", "11": "vegetables", "12": "nuts_and_seeds", "13": "meat",
    "14": "beverages", "15": "seafood", "16": "legumes", "17": "meat",
    "18": "bakery", "19": "sweeteners", "20": "grains",
}
# Reviewed staple IDs first, then rotate categories rather than relying on file order.
STAPLES = """170457 170026 170000 169230 171287 171474 174030 168877 168878 169736
170688 172420 172421 173756 173757 171284 172217 173414 171413 173410 172688
171688 173944 168462 170379 170393 169703 169704 172430 172475 175167
171077 171534 171477 169737 169756 169757""".split()

COMMON = {
    "poultry": ("chicken,", "turkey,"),
    "meat": ("beef,", "lamb,", "pork,"),
    "seafood": ("fish, salmon", "fish, tuna", "fish, cod", "crustaceans, shrimp"),
    "grains": ("rice,", "pasta,", "oats", "quinoa", "barley,", "wheat flour"),
    "dairy": ("milk,", "yogurt,", "cheese, mozzarella", "cheese, feta"),
}


def category(group, name):
    if group == "1" and name.startswith(("egg,", "egg ")):
        return "eggs"
    if group == "1" and name.startswith("butter,"):
        return "oils_and_fats"
    if group == "6" and not name.startswith(("sauce", "gravy", "gravies")):
        return "other"
    if group == "19" and not name.startswith(("sugar", "honey", "molasses", "syrup", "sweetener")):
        return "other"
    return GROUPS.get(group, "other")


def preparation(name):
    for state in ("fried", "roasted", "boiled", "baked", "cooked", "canned", "frozen", "dried", "raw"):
        if re.search(r"\b" + state + r"\b", name):
            return state
    return "dried" if re.search(r", dry(?:,|$)", name) else "unspecified"


def rows(archive, table, required):
    files = [p for p in archive.namelist() if p.split("/")[-1] == table + ".csv"]
    if len(files) != 1:
        raise ValueError(f"Expected one {table}.csv")
    with archive.open(files[0]) as stream, TextIOWrapper(stream, encoding="utf-8-sig", newline="") as text:
        reader = csv.DictReader(text, strict=True)
        if not set(required.split()).issubset(reader.fieldnames or []):
            raise ValueError(f"Missing columns in {table}.csv")
        for row in reader:
            if None in row or any(row[k] is None for k in required.split()):
                raise ValueError(f"{table}.csv line {reader.line_num}: malformed row")
            yield row


def amount(value, unit, field):
    unit = unit.lower().replace("µ", "u").replace("μ", "u")
    target = field.rsplit("_", 1)[1]
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"Invalid amount for {field}") from None
    if not number.is_finite() or number < 0 or number > Decimal("1e14") or len(value) > 24:
        raise ValueError(f"Invalid amount for {field}")
    if unit != target:
        if unit not in MASS or target not in MASS:
            raise ValueError(f"Unexpected {unit} for {field}")
        number = number * MASS[unit] / MASS[target]
    if number >= 100_000_000 or number.normalize().as_tuple().exponent < -6:
        raise ValueError(f"Unsupported precision for {field}")
    return number


def read_catalog(path):
    with ZipFile(path) as archive:
        units = {}
        for row in rows(archive, "nutrient", "id unit_name"):
            key = row["id"]
            if key in units:
                raise ValueError(f"Duplicate nutrient {key}")
            units[key] = row["unit_name"]
        foods = {}
        for row in rows(archive, "food", "fdc_id data_type description food_category_id"):
            key, name = row["fdc_id"], row["description"].strip()
            if row["data_type"] != DATASET:
                raise ValueError("Only SR Legacy is supported.")
            if not re.fullmatch("[1-9][0-9]{0,15}", key) or key in foods or not 1 <= len(name) <= 255:
                raise ValueError(f"Invalid or duplicate food {key}")
            foods[key] = (name, category(row["food_category_id"], name.lower()), preparation(name.lower()))
        values = defaultdict(dict)
        for row in rows(archive, "food_nutrient", "fdc_id nutrient_id amount"):
            key, nutrient = row["fdc_id"], row["nutrient_id"]
            if nutrient not in MAPPING or not row["amount"].strip():
                continue
            if key not in foods or nutrient not in units or nutrient in values[key]:
                raise ValueError(f"Unknown or duplicate FDC {key}, nutrient {nutrient}")
            try:
                values[key][nutrient] = amount(row["amount"], units[nutrient], MAPPING[nutrient])
            except ValueError as error:
                raise ValueError(f"FDC {key}, nutrient {nutrient}: {error}") from error
    if not values:
        raise ValueError("No mapped nutrient values.")
    return foods, values


def ranked(foods, values):
    for key in STAPLES:
        if key in values:
            yield key
    groups = defaultdict(list)
    for key in values:
        if key in STAPLES:
            continue
        name, group, state = foods[key]
        basic = state in ("raw", "boiled", "dried", "cooked")
        common = name.lower().startswith(COMMON.get(group, ()))
        groups[group].append((not common, not basic, len(name), int(key), key))
    for group in groups.values():
        group.sort()
    for batch in zip_longest(*(groups[g] for g in sorted(groups))):
        for item in batch:
            if item:
                yield item[-1]


def map_values(data):
    fields = {field: data.get(key) for key, field in MAPPING.items() if key not in ENERGY}
    fields["energy_kcal"] = next((data[k] for k in ENERGY if k in data), None)
    return fields
