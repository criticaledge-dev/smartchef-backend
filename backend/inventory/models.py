import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.validators import MinValueValidator
from django.db import models

from recipes.models import RecipeIngredient


class StorageLocation(models.TextChoices):
    REFRIGERATOR = "refrigerator", "Refrigerator"
    FREEZER = "freezer", "Freezer"
    PANTRY = "pantry", "Pantry"
    COUNTERTOP = "countertop", "Countertop"
    OTHER = "other", "Other"


class InventorySource(models.TextChoices):
    MANUAL = "manual"
    IMAGE_RECOGNITION = "image_recognition"
    SHOPPING_LIST = "shopping_list"
    BARCODE = "barcode"


class InventoryItem(models.Model):
    id = models.UUIDField(primary_key=True, editable=False, default=uuid.uuid4)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    storage_location = models.CharField(max_length=16, choices=StorageLocation, default=StorageLocation.OTHER)
    quantity = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True,
                                   validators=[MinValueValidator(0)])
    unit = models.CharField(max_length=20, blank=True, choices=RecipeIngredient.Unit)
    note = models.CharField(max_length=1000, blank=True)
    source = models.CharField(max_length=24, choices=InventorySource, default=InventorySource.MANUAL, editable=False)
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-added_at", "id"]
        indexes = [
            models.Index(fields=["user", "-added_at", "id"], name="inventory_by_owner"),
            models.Index(fields=["user", "ingredient"], name="inventory_by_food"),
            models.Index(fields=["user", "storage_location"], name="inventory_by_location"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(storage_location__in=StorageLocation.values),
                                   name="inventory_location_valid"),
            models.CheckConstraint(condition=models.Q(source__in=InventorySource.values),
                                   name="inventory_source_valid"),
            models.CheckConstraint(condition=models.Q(unit__in=["", *RecipeIngredient.Unit.values]),
                                   name="inventory_unit_valid"),
            models.CheckConstraint(condition=models.Q(quantity=None) |
                                   (models.Q(quantity__gte=0) & ~models.Q(unit="")),
                                   name="inventory_quantity_with_unit"),
        ]


class BulkReceipt(models.Model):
    """Keep the request fingerprint and original order without copying personal notes."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    key = models.CharField(max_length=128)
    fingerprint = models.CharField(max_length=64)
    item_ids = ArrayField(models.UUIDField())

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="inventory_request_once")]
