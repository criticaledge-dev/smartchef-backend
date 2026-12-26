from flask import Flask, request, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from datetime import date
from itertools import product
import os

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("SMARTCHEF_DB", "sqlite:///chef.db")
db = SQLAlchemy(app)


class State(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.JSON, nullable=False)


with app.app_context():
    db.create_all()

# Illustrative macros in grams per 100 g: protein, carbs, fat.
foods = dict(
    Egg=(13, 1, 10),
    Tomato=(1, 4, 0),
    Pepper=(1, 6, 0),
    Oil=(0, 0, 100),
    Chicken=(31, 0, 4),
    Rice=(3, 28, 0),
    Lentils=(9, 20, 0),
    Yogurt=(5, 5, 3),
    Oats=(13, 68, 7),
    Banana=(1, 23, 0),
    Tofu=(14, 3, 8),
    Potato=(2, 20, 0),
)
recipes = [
    ("Breakfast", "Menemen", 15, dict(Egg=150, Tomato=150, Pepper=60, Oil=10)),
    ("Breakfast", "Banana oats", 5, dict(Oats=70, Banana=120)),
    ("Breakfast", "Yogurt bowl", 5, dict(Yogurt=200, Oats=60, Banana=100)),
    ("Lunch", "Chicken rice bowl", 20, dict(Chicken=150, Rice=230, Tomato=100, Oil=10)),
    ("Lunch", "Lentil pilaf", 25, dict(Lentils=220, Rice=180, Oil=12)),
    ("Lunch", "Pepper tofu", 15, dict(Tofu=180, Pepper=100, Rice=200, Oil=10)),
    ("Dinner", "Chicken and potatoes", 30, dict(Chicken=170, Potato=300, Oil=12)),
    (
        "Dinner",
        "Tomato lentil stew",
        25,
        dict(Lentils=300, Tomato=150, Potato=200, Oil=10),
    ),
    ("Dinner", "Tofu rice skillet", 20, dict(Tofu=200, Rice=250, Oil=8)),
    ("Snack", "Banana", 1, dict(Banana=150)),
    ("Snack", "Oat bites", 10, dict(Oats=45, Banana=100)),
    ("Snack", "Yogurt with oats", 2, dict(Yogurt=180, Oats=35)),
]
default = dict(
    age=23,
    height=178,
    weight=75,
    sex="M",
    activity="Light",
    diet="All",
    fridge=["Chicken", "Rice", "Tomato", "Oil", "Egg", "Pepper"],
    avoid=[],
)
slots = dict(Breakfast=0.23, Lunch=0.32, Dinner=0.33, Snack=0.12)
activity = {"Low": 1.2, "Light": 1.375, "Active": 1.55}


def valid(p):
    return (
        isinstance(p, dict)
        and p.keys() == default.keys()
        and all(
            type(p[k]) in (int, float) and lo <= p[k] <= hi
            for k, lo, hi in [
                ("age", 19, 78),
                ("weight", 40, 200),
                ("height", 140, 220),
            ]
        )
        and p["sex"] in ["M", "F"]
        and p["activity"] in list(activity)
        and p["diet"] in ["All", "Vegetarian", "Vegan"]
        and all(
            isinstance(p[k], list)
            and all(isinstance(f, str) and f in foods for f in p[k])
            for k in ["fridge", "avoid"]
        )
    )


def dashboard(p, log):
    rest = round(
        10 * p["weight"]
        + 6.25 * p["height"]
        - 5 * p["age"]
        + (5 if p["sex"] == "M" else -161)
    )
    target = round(rest * activity[p["activity"]])
    blocked = set(p["avoid"])
    if p["diet"] != "All":
        blocked.add("Chicken")
    if p["diet"] == "Vegan":
        blocked.update(["Yogurt", "Egg"])
    options = {k: [] for k in slots}
    for slot, name, minutes, items in recipes:
        if blocked.intersection(items):
            continue
        macros = [
            round(sum(foods[f][i] * g / 100 for f, g in items.items()), 1)
            for i in range(3)
        ]
        kcal = round(sum(x * y for x, y in zip(macros, [4, 4, 9])))
        missing = sorted(set(items) - set(p["fridge"]))
        fit = max(0, 1 - abs(kcal - target * slots[slot]) / (target * slots[slot]))
        score = round(
            55 * (1 - len(missing) / len(items))
            + 35 * fit
            + 10 * (1 - min(minutes / 40, 1))
        )
        options[slot].append(
            dict(
                name=name,
                kcal=kcal,
                macros=macros,
                missing=missing,
                score=score,
                grams=items,
                minutes=minutes,
            )
        )
    for rows in options.values():
        rows.sort(key=lambda r: -r["score"])
    choices = product(*(rows or [None] for rows in options.values()))

    def rating(combo):
        meals = [m for m in combo if m]
        return (
            sum(m["score"] for m in meals)
            - 150 * abs(sum(m["kcal"] for m in meals) - target) / target
        )

    plan = dict(zip(slots, max(choices, key=rating)))
    return dict(
        profile=p,
        foods=list(foods),
        rest=rest,
        target=target,
        options=options,
        plan=plan,
        log=log,
    )


@app.get("/")
def home():
    return send_from_directory(app.root_path, "index.html")


@app.get("/health/")
def health():
    return dict(status="ok")


@app.route("/api/day", methods=["GET", "POST"])
def day():
    row = db.session.get(State, 1)
    today = date.today().isoformat()
    data = row.data if row else {}
    p = data.get("profile", default)
    log = dict(data.get("log", {})) if data.get("day") == today else {}
    if request.method == "POST":
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return dict(error="Expected JSON object"), 400
        if set(body) == {"profile"} and valid(body["profile"]):
            p = body["profile"]
        elif set(body) == {"slot", "name"} and body["slot"] in list(slots):
            slot = body["slot"]
            if body["name"] is None:
                log.pop(slot, None)
            else:
                meal = next(
                    (
                        m
                        for m in dashboard(p, log)["options"][slot]
                        if m["name"] == body["name"]
                    ),
                    None,
                )
                if not meal:
                    return dict(error="Unavailable recipe"), 400
                log[slot] = meal
        else:
            return dict(error="Check profile fields and ranges"), 400
        db.session.merge(State(id=1, data=dict(profile=p, day=today, log=log)))
        db.session.commit()
    return dashboard(p, log)


if __name__ == "__main__":
    app.run(port=5003)
