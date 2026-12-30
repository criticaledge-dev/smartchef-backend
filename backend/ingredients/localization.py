import unicodedata

from django.utils.translation.trans_real import parse_accept_lang_header

CATEGORIES = {
    "vegetables": "Sebzeler", "fruits": "Meyveler", "grains": "Tahıllar",
    "legumes": "Baklagiller", "meat": "Et", "poultry": "Kümes hayvanları",
    "seafood": "Deniz ürünleri", "dairy": "Süt ürünleri", "eggs": "Yumurta",
    "nuts_and_seeds": "Kuruyemişler ve tohumlar", "oils_and_fats": "Yağlar",
    "herbs_and_spices": "Otlar ve baharatlar", "beverages": "İçecekler",
    "sweeteners": "Tatlandırıcılar", "sauces_and_condiments": "Soslar ve çeşniler",
    "bakery": "Fırın ürünleri", "other": "Diğer",
}
STATES_TR = {
    "raw": "Çiğ", "cooked": "Pişmiş", "boiled": "Haşlanmış", "baked": "Fırında pişmiş",
    "fried": "Kızartılmış", "dried": "Kurutulmuş", "frozen": "Dondurulmuş", "canned": "Konserve",
    "roasted": "Kavrulmuş", "unspecified": "Belirtilmemiş",
}


def normalize(text):
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("ı", "i"))
    chars = (c if c.isalnum() else " " for c in decomposed if not unicodedata.combining(c))
    return " ".join("".join(chars).split())


def language(request):
    if "lang" in request.query_params:
        explicit = request.query_params["lang"].lower().replace("_", "-").split("-")[0]
        return "tr" if explicit == "tr" else "en"
    for tag, weight in parse_accept_lang_header(request.headers.get("Accept-Language", "")):
        code = tag.split("-")[0]
        if weight and code in ("en", "tr"):
            return code
    return "en"


def category_label(category, lang):
    if not category:
        return None
    return CATEGORIES.get(category.slug, category.name) if lang == "tr" else category.name


def state_label(state, lang):
    return STATES_TR.get(state, state.title()) if lang == "tr" else state.title()
