import os, unittest

os.environ["SMARTCHEF_DB"] = "sqlite://"
from run import app, default


class Demo(unittest.TestCase):
    def test_flow(self):
        c = app.test_client()
        post = lambda **data: c.post("/api/day", json=data)
        get = lambda: c.get("/api/day").json
        self.assertEqual(get()["rest"], 1752)
        self.assertEqual(post(profile={**default, "age": -1}).status_code, 400)
        self.assertEqual(post(slot="Lunch", name="Chicken rice bowl").status_code, 200)
        self.assertIn("Lunch", get()["log"])
        self.assertEqual(post(slot="Lunch", name=None).status_code, 200)
        self.assertFalse(get()["log"])
        for diet in ["Vegetarian", "Vegan"]:
            post(profile={**default, "diet": diet})
            self.assertNotIn("Chicken", str(get()["options"]))
        self.assertNotIn("Egg", str(get()["options"]))
        self.assertEqual(post(slot="Lunch", name="Chicken rice bowl").status_code, 400)
        post(profile={**default, "avoid": get()["foods"]})
        self.assertFalse(any(get()["plan"].values()))
