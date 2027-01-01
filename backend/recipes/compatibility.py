"""Personal ingredient screening. Read-only. No per-user state shared between calls."""
from decimal import Decimal as D

from ingredients.allergens import CLEAR, MAY, UNKNOWN, WARNING, YES, evidence_status, localized_food, reference_list
from profiles.models import DietaryPreferences

from .nutrition import personalize, recipe_nutrition, selected_lines
from .personal import RecipeInteraction

OK, FAIL, CHECK = "compatible", "incompatible", "uncertain"
STATUS = {YES: FAIL, MAY: CHECK, UNKNOWN: CHECK, CLEAR: OK}
ANIMAL = {"egg", "milk", "fish", "meat", "shellfish", "animal", "honey"}
FORBIDDEN = {
    "omnivore": set(), "flexitarian": set(), "vegan": ANIMAL,
    "vegetarian": {"meat", "fish", "shellfish", "animal"}, "pescatarian": {"meat", "animal"},
}
MESSAGES = {
    "allergy": ("Alerjen kontrolü", "Allergen check"),
    "intolerance": ("İntolerans kontrolü", "Intolerance check"),
    "religion": ("İçerik veya sertifika kontrolü", "Ingredient or certification check"),
    "diet": ("Beslenme türü", "Diet type"),
    "excluded": ("Hariç tutulan malzeme", "Excluded ingredient"),
    "unknown": ("Bileşim bilgisi eksik", "Incomplete composition"),
    "special": ("Özel diyet", "Special diet"),
    "incompatible": ("Uyumsuz", "Incompatible"),
    "uncertain": ("Belirsiz", "Uncertain"),
    "compatible": ("Uyumlu", "Compatible"),
    "preferences": ("Beslenme tercihleri eksik", "Dietary preferences missing"),
}
REFERENCES = {"tgk-allergens", "eu-annex-ii", "eu-gluten", "diet-patterns", "milk-protein", "kosher-inputs", "hak-scope"}


def combine(states):
    values = set(states)
    if FAIL in values:
        return FAIL
    return CHECK if CHECK in values or not values else OK


def diet_check(kind, assessment):
    if kind == "omnivore":
        return OK
    if not assessment:
        return CHECK
    if assessment.reviewed and assessment.origin in FORBIDDEN.get(kind, ANIMAL):
        return FAIL
    if assessment.origin == "unknown" or not assessment.reviewed or assessment.flags.get("rennet") == "unknown":
        return CHECK
    if assessment.compound:
        return CHECK
    return OK


def religion(code, item):
    if not item or not item.reviewed:
        return CHECK
    banned = {
        "no_pork": ("pork",), "no_beef": ("beef",), "no_alcohol": ("alcohol",),
        "halal": ("alcohol", "pork"), "kosher": ("pork",),
    }
    if any(item.flags.get(key) == "contains" for key in banned.get(code, ())):
        return FAIL
    if code == "kosher" and item.origin == "shellfish":
        return FAIL
    if code in ("halal", "kosher") or code not in banned:
        return CHECK
    if any(item.flags.get(key) == "unknown" for key in banned[code]):
        return CHECK
    if item.compound or item.origin == "unknown":
        return CHECK
    if code in ("no_beef", "no_pork") and item.origin in ("animal", "meat"):
        if not any(item.flags.get(k) == "contains" for k in ("beef", "pork", "poultry", "lamb")):
            return CHECK
    return OK


def lactose(assessment, milk):
    if not assessment:
        return CHECK
    value = assessment.flags.get("lactose")
    if value == "contains" and assessment.reviewed:
        return FAIL
    if value == "lactose_free" and assessment.reviewed:
        return OK
    if value == "unknown" or milk != CLEAR or assessment.compound:
        return CHECK
    return OK


def screen_nutrients(code, nutrition):
    values = nutrition["per_serving_nutrition"]
    if code == "high_protein":
        kcal, grams = values["energy_kcal"], values["protein_g"]
        if grams is not None and kcal is not None and D(kcal) > 0:
            return (OK if D(grams) * 400 >= D(kcal) * 20 else FAIL), "protein_energy_20_percent"
    if code == "low_fat":
        fat = nutrition["per_100g_nutrition"]["fat_g"]
        if fat is not None:
            return (OK if D(fat) <= 3 else FAIL), "input_solid_3g_per_100g"
    return CHECK, "whole_diet_or_evidence_required"


def preferences_for(user):
    return DietaryPreferences.objects.filter(user=user).prefetch_related(
        "allergies", "intolerances", "religious_restrictions", "favorite_cuisines",
        "ingredient_choices", "special_diets",
    ).first()


class SearchPolicy:
    """Read preferences once and keep request overrides out of persisted models."""

    def __init__(self, user, params):
        self.require_profile = params.get("use_profile_preferences") or params.get("compatible_only")
        self.profile = preferences_for(user) if self.require_profile else None
        self.diet = params.get("diet_type")
        self.allergies = set(params.get("exclude_allergens", ()))
        self.strict = params.get("special_diets", ())


def evaluate(recipe, user, *, include_optional=False, optional_positions=(), lang="en",
             policy=None, nutrition=None, servings=None, unit_system="us", day=None, meal_type=None):
    lines = selected_lines(recipe, include_optional, optional_positions)
    prefs = policy.profile if policy else preferences_for(user)
    diet = prefs.diet_type if prefs else None
    allergies = {a.code for a in prefs.allergies.all()} if prefs else set()
    intolerances = [i.code for i in prefs.intolerances.all()] if prefs else []
    religions = [i.code for i in prefs.religious_restrictions.all()] if prefs else []
    choices = {i.ingredient_id: i.kind for i in prefs.ingredient_choices.all()} if prefs else {}
    selections = {d.code: d.mode for d in prefs.special_diets.all()} if prefs else {}
    if policy:
        allergies.update(policy.allergies)
        selections.update(dict.fromkeys(policy.strict, "strict"))
    nutrition = nutrition or recipe_nutrition(recipe, servings or recipe.default_servings, include_optional=include_optional,
                                 optional_positions=optional_positions, unit_system=unit_system, lang=lang)
    if day is not None:
        personalize(nutrition, user, day, meal_type)
    refs = REFERENCES.union(nutrition["references"])
    tr = lang == "tr"
    reasons, hard, diet_states, suggested, matches, unknown = [], [], [], set(), [], {}
    special = {key: [] for key in selections}
    result = dict(allergens_detected=[], possible_allergens=[], intolerance_conflicts=[],
                  excluded_ingredients=[], religious_conflicts=[], special_diet_results=[],
                  preferred_matches=matches, reasons=reasons, language=lang,
                  warnings=[WARNING[not tr]], nutrition_warnings=nutrition["warnings"],
                  daily_target_comparison=nutrition.get("daily_target_comparison"),
                  meal_target_comparison=nutrition.get("meal_target_comparison"),
                  included_positions=[x.position for x in lines])

    def explain(rule, code, status, row=None, strict=True):
        if strict:
            hard.append(status)
        if status == OK:
            return
        message = MESSAGES[rule][not tr] + " · " + code + " · " + MESSAGES[status][not tr]
        entry = dict(rule=rule, code=code, status=status, hard=strict, message=message)
        if row:
            entry.update(row)
            if status == CHECK and strict:
                unknown[row["position"]] = row
            if strict and row["optional"]:
                suggested.add(row["position"])
        reasons.append(entry)
        return entry

    if not prefs and (not policy or policy.require_profile):
        explain("preferences", "missing", CHECK)
    elif prefs and recipe.cuisine_id in {c.code for c in prefs.favorite_cuisines.all()}:
        matches.append(dict(kind="cuisine", code=recipe.cuisine_id))
    interaction = None if policy else RecipeInteraction.objects.filter(user=user, recipe=recipe).first()
    if interaction and interaction.favorited_at:
        matches.append(dict(kind="favorite_recipe"))
    if interaction and interaction.recommendation_preference != "normal":
        matches.append(dict(kind="recipe_preference", code=interaction.recommendation_preference))

    for line in lines:
        food = line.ingredient
        assessment = getattr(food, "assessment", None)
        row = dict(position=line.position, ingredient_id=food.pk, optional=line.optional,
                   name=localized_food(food, lang), source_url=assessment.source_url if assessment else None)
        evidence = {r.allergy_id: r for r in food.allergen_findings.all()}
        if assessment:
            refs.add(assessment.source.slug)
        if not assessment or not assessment.reviewed or assessment.compound or not food.is_active or assessment.origin == "unknown":
            unknown[line.position] = row
            if not assessment or not assessment.reviewed or not food.is_active or assessment.origin == "unknown":
                explain("unknown", "identity", CHECK, row)
        if choices.get(food.pk) == "excluded":
            result["excluded_ingredients"].append(explain("excluded", "excluded", FAIL, row))
        elif food.pk in choices:
            matches.append(dict(row, kind=choices[food.pk]))

        def status(code):
            return evidence_status(evidence.get(code))

        for code in sorted(evidence.keys() | allergies):
            finding = evidence.get(code)
            level = status(code)
            if level in (YES, MAY):
                refs.add(finding.source.slug)
                bucket = "allergens_detected" if level == YES else "possible_allergens"
                result[bucket].append(dict(row, code=code, status=level, reference=finding.source.slug,
                                           evidence_url=finding.source_url, reviewed=finding.reviewed))
            if code in allergies:
                explain("allergy", code, STATUS[level], dict(row, finding=level), strict=True)

        gluten = STATUS[status("gluten_cereals")]
        if assessment and assessment.flags.get("gluten") == "unknown" and gluten != FAIL:
            gluten = CHECK
        for code in intolerances:
            state = CHECK
            if code == "gluten":
                state = gluten
            elif code == "lactose":
                state = lactose(assessment, status("milk"))
            if state != OK:
                result["intolerance_conflicts"].append(explain("intolerance", code, state, row))
        for code in religions:
            state = religion(code, assessment)
            if state != OK:
                result["religious_conflicts"].append(explain("religion", code, state, row))
        if policy and policy.diet:
            explain("diet", policy.diet, diet_check(policy.diet, assessment), row)
        state = diet_check(diet, assessment) if diet else CHECK
        if diet == "flexitarian" and assessment and assessment.origin == "meat":
            matches.append(dict(row, kind="flexitarian_meat"))
        diet_states.append(state)
        if diet:
            explain("diet", diet, state, row, diet != "flexitarian")
        for code, state in (("gluten_free", gluten), ("dairy_free", STATUS[status("milk")])):
            if code in special:
                special[code].append(state)
                explain("special", code, state, row, selections[code] == "strict")

    for key, mode in selections.items():
        if key in ("gluten_free", "dairy_free"):
            state, criterion = combine(special[key]), "ingredient_screen"
        else:
            state, criterion = screen_nutrients(key, nutrition)
            explain("special", key, state, strict=mode == "strict")
            if key in ("low_fat", "high_protein"):
                refs.add("eu-composition")
        result["special_diet_results"].append(dict(code=key, mode=mode, status=state, criterion=criterion))
        if state == OK and mode == "preferred":
            matches.append(dict(kind="special_diet", code=key))

    overall = combine(hard or [OK])
    result.update(
        overall_status=overall, eligible_for_recommendation=overall == OK and not (
            interaction and interaction.recommendation_preference == "never"),
        diet_compatibility=dict(diet_type=diet, status=combine(diet_states)),
        uncertain_ingredients=list(unknown.values()), suggested_optional_exclusions=sorted(suggested),
        references=[] if policy else reference_list(refs, lang),
    )
    return result
