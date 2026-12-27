import secrets
from datetime import timedelta

from django.core.cache import cache
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .models import User

ROOT = "/api/v1/auth/"


class AuthTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = secrets.token_urlsafe(24)
        cls.user = User.objects.create_user("Alice@example.com", cls.password)
        cls.other = User.objects.create_user("bob@example.com", cls.password)

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.credentials = {"email": self.user.email.upper(), "password": self.password}
        self.refresh = RefreshToken.for_user(self.user)
        self.access = self.refresh.access_token

    def post(self, action, **body):
        return self.client.post(ROOT + action + "/", body, format="json")

    def register(self, **overrides):
        body = dict(email=" New@Example.com ", first_name="New", last_name="User",
                    password=self.password, password_confirm=self.password)
        return self.post("register", **(body | overrides))

    def authorize(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def deactivate(self):
        self.user.is_active = False
        self.user.save()

    def test_register(self):
        result = self.register()
        self.assertEqual(result.status_code, 201)
        user = User.objects.get(email="new@example.com")
        self.assertEqual(result.json(), dict(id=str(user.pk), email=user.email,
                                             first_name="New", last_name="User"))

    def test_password_hashed(self):
        self.register()
        user = User.objects.get(email="new@example.com")
        self.assertNotEqual(user.password, self.password)
        self.assertTrue(user.check_password(self.password))

    def test_privilege_fields_ignored(self):
        self.register(is_staff=True, is_superuser=True, is_active=False, groups=[1])
        user = User.objects.get(email="new@example.com")
        self.assertFalse(user.is_staff or user.is_superuser or user.groups.exists())
        self.assertTrue(user.is_active)

    def test_superuser_manager(self):
        admin = User.objects.create_superuser("Admin@example.com", self.password)
        self.assertTrue(admin.is_superuser and admin.is_staff)
        self.assertEqual(admin.email, "admin@example.com")

    def test_duplicate(self):
        self.assertEqual(self.register(email=self.user.email).status_code, 400)

    def test_case_duplicate(self):
        self.assertEqual(self.register(email=self.user.email.upper()).status_code, 400)

    def test_database_case_constraint(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.other.pk).update(email=self.user.email.upper())

    def test_invalid_email(self):
        self.assertEqual(self.register(email="invalid").status_code, 400)

    def test_weak_passwords(self):
        for weak in ("aB1!xyz", "password", "945823740231"):
            self.assertEqual(self.register(password=weak, password_confirm=weak).status_code, 400)
            self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_mismatch(self):
        self.assertEqual(self.register(password_confirm="different").status_code, 400)

    def test_login(self):
        result = self.post("login", **self.credentials)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(set(result.data), {"access", "refresh", "user"})
        self.assertEqual(result.data["user"]["id"], str(self.user.pk))
        for kind, token_class, lifetime in (("access", AccessToken, 900),
                                             ("refresh", RefreshToken, 604800)):
            token = token_class(result.data[kind])
            self.assertEqual(token["exp"] - token["iat"], lifetime)

    def test_login_generic_error(self):
        wrong = self.post("login", email=self.user.email, password="wrong")
        unknown = self.post("login", email="absent@example.com", password=self.password)
        self.assertEqual((wrong.status_code, unknown.status_code), (401, 401))
        self.assertEqual(wrong.json(), unknown.json())

    def test_inactive_login(self):
        self.deactivate()
        self.assertEqual(self.post("login", **self.credentials).status_code, 401)

    def test_inactive_refresh(self):
        self.deactivate()
        self.assertEqual(self.post("refresh", refresh=str(self.refresh)).status_code, 401)

    def test_me_isolation(self):
        self.authorize(self.access)
        result = self.client.get(ROOT + "me/", {"id": str(self.other.pk)})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), dict(id=str(self.user.pk), email=self.user.email,
                                             first_name="", last_name=""))

    def test_me_missing(self):
        self.assertEqual(self.client.get(ROOT + "me/").status_code, 401)

    def test_invalid_and_expired(self):
        self.access.set_exp(lifetime=timedelta(minutes=-1))
        self.refresh.set_exp(lifetime=timedelta(minutes=-1))
        for token in ("invalid", self.access, self.refresh):
            self.authorize(token)
            self.assertEqual(self.client.get(ROOT + "me/").status_code, 401)
            self.assertEqual(self.post("refresh", refresh=str(token)).status_code, 401)

    def test_refresh_rotation(self):
        old = str(self.refresh)
        result = self.post("refresh", refresh=old)
        self.assertEqual(result.status_code, 200)
        self.assertNotEqual(old, result.data["refresh"])
        self.authorize(result.data["access"])
        self.assertEqual(self.client.get(ROOT + "me/").status_code, 200)
        self.assertEqual(self.post("refresh", refresh=old).status_code, 401)
        self.assertEqual(self.post("refresh", refresh=result.data["refresh"]).status_code, 200)

    def test_logout_requires_auth(self):
        self.assertEqual(self.post("logout", refresh=str(self.refresh)).status_code, 401)

    def test_logout(self):
        self.authorize(self.access)
        self.assertEqual(self.post("logout", refresh=str(self.refresh)).status_code, 204)
        self.assertEqual(self.post("refresh", refresh=str(self.refresh)).status_code, 401)
        self.assertEqual(self.client.get(ROOT + "me/").status_code, 200)

    def test_logout_other_user(self):
        self.authorize(self.access)
        other = str(RefreshToken.for_user(self.other))
        self.assertEqual(self.post("logout", refresh=other).status_code, 403)
        self.assertEqual(self.post("refresh", refresh=other).status_code, 200)

    def test_public_health(self):
        self.authorize("invalid")
        self.assertEqual(self.client.get("/health/").status_code, 200)

    def test_throttling(self):
        for action, limit in (("login", 10), ("register", 5), ("refresh", 30)):
            for _ in range(limit):
                self.assertEqual(self.post(action).status_code, 400)
            self.assertEqual(self.post(action).status_code, 429)
