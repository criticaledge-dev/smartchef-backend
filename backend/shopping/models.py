import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from inventory.models import UnitSystem
from recipes.models import RecipeIngredient


class Timestamped(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class ShoppingList(Timestamped):
    class Status(models.TextChoices):
        ACTIVE = "active"
        COMPLETED = "completed"
        ARCHIVED = "archived"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    description = models.TextField(max_length=2000, blank=True)
    status = models.CharField(max_length=12, choices=Status, default=Status.ACTIVE)
    deleted_at = models.DateTimeField(null=True)
    # Re-evaluate the whole selection, including recipes previously covered by stock.
    selections = models.JSONField(default=dict)
    low_stock = models.JSONField(default=list)

    class Meta:
        indexes = [models.Index(fields=["user", "status", "-updated_at"])]
        constraints = [models.CheckConstraint(condition=Q(status__in=["active", "completed", "archived"]),
                                              name="shopping_status_valid")]


class ShoppingItem(Timestamped):
    class Source(models.TextChoices):
        MANUAL = "manual"
        RECIPE = "recipe"
        LOW_STOCK = "low_stock"

    shopping_list = models.ForeignKey(ShoppingList, related_name="items", on_delete=models.CASCADE)
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    required_quantity = models.DecimalField(max_digits=20, decimal_places=6, null=True)
    unit = models.CharField(max_length=20, choices=RecipeIngredient.Unit, blank=True)
    unit_system = models.CharField(max_length=8, choices=UnitSystem, blank=True)
    purchased_quantity = models.DecimalField(max_digits=20, decimal_places=6, null=True, default=0)
    transferred_quantity = models.DecimalField(max_digits=20, decimal_places=6, default=0)
    checked = models.BooleanField(default=False)
    note = models.CharField(max_length=1000, blank=True)
    source = models.CharField(max_length=12, choices=Source, default=Source.MANUAL)
    recipes = models.ManyToManyField("recipes.Recipe", blank=True)
    threshold = models.ForeignKey("inventory.StockThreshold", on_delete=models.SET_NULL, null=True)
    calculation = models.JSONField(default=dict)
    removed_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["shopping_list", "ingredient"])]
        constraints = [
            models.CheckConstraint(condition=Q(required_quantity__gte=0) & Q(transferred_quantity__gte=0)
                & (Q(purchased_quantity__gte=F("transferred_quantity")) |
                   Q(purchased_quantity=None, transferred_quantity=0)), name="shopping_amounts_valid"),
            models.CheckConstraint(condition=Q(unit__in=RecipeIngredient.Unit.values) |
                Q(unit="", unit_system="", required_quantity=None, transferred_quantity=0)
                & (Q(purchased_quantity=0) | Q(purchased_quantity=None)), name="shopping_unit_valid"),
            models.CheckConstraint(condition=Q(unit_system__in=["", *UnitSystem.values]),
                                   name="shopping_standard_valid"),
            models.CheckConstraint(condition=Q(source__in=["manual", "recipe", "low_stock"]),
                                   name="shopping_source_valid"),
        ]


class Transfer(Timestamped):
    item = models.ForeignKey(ShoppingItem, related_name="transfers", on_delete=models.PROTECT)
    movement = models.OneToOneField("inventory.StockMovement", on_delete=models.PROTECT)
    # In the shopping item's original unit; movement retains the actual lot unit.
    quantity = models.DecimalField(max_digits=20, decimal_places=6)


class Receipt(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    key = models.CharField(max_length=128)
    digest = models.CharField(max_length=64)
    result = models.JSONField()
    status_code = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="unique_shopping_request")]
