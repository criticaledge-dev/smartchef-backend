import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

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


class UnitSystem(models.TextChoices):
    US = "us"
    TR = "tr"
    METRIC = "metric"


class ExpirationType(models.TextChoices):
    USE_BY = "use_by"
    BEST_BEFORE = "best_before"
    UNKNOWN = "unknown"


class ExpirationSource(models.TextChoices):
    PRODUCT_LABEL = "product_label"
    MANUAL_ESTIMATE = "manual_estimate"
    UNKNOWN = "unknown"


def default_days():
    return [7, 3, 1]


class InventoryItem(models.Model):
    id = models.UUIDField(primary_key=True, editable=False, default=uuid.uuid4)
    purchased_date = models.DateField(null=True, blank=True)
    opened_date = models.DateField(null=True, blank=True)
    expiration_date = models.DateField(null=True, blank=True)
    expiration_type = models.CharField(max_length=16, choices=ExpirationType, default=ExpirationType.UNKNOWN)
    expiration_date_source = models.CharField(max_length=20, choices=ExpirationSource, default=ExpirationSource.UNKNOWN)
    manufacturer_storage_instructions = models.TextField(max_length=2000, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    storage_location = models.CharField(max_length=16, choices=StorageLocation, default=StorageLocation.OTHER)
    quantity = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True,
                                   validators=[MinValueValidator(0)])
    unit = models.CharField(max_length=20, blank=True, choices=RecipeIngredient.Unit)
    unit_system = models.CharField(max_length=8, blank=True, choices=UnitSystem)
    note = models.CharField(max_length=1000, blank=True)
    source = models.CharField(max_length=24, choices=InventorySource, default=InventorySource.MANUAL, editable=False)
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-added_at", "id"]
        indexes = [
            models.Index(fields=["user", "expiration_date", "id"], name="inventory_expiration"),
            models.Index(fields=["user", "-added_at", "id"], name="inventory_by_owner"),
            models.Index(fields=["user", "ingredient"], name="inventory_by_food"),
            models.Index(fields=["user", "storage_location"], name="inventory_by_location"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(expiration_type__in=ExpirationType.values,
                                                       expiration_date_source__in=ExpirationSource.values),
                                   name="inventory_date_codes"),
            models.CheckConstraint(condition=models.Q(purchased_date__lte=models.F("opened_date")),
                                   name="inventory_date_order"),
            models.CheckConstraint(condition=models.Q(unit_system__in=["", *UnitSystem.values]),
                                   name="inventory_system_valid"),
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
    response = models.JSONField(null=True)
    response_status = models.PositiveSmallIntegerField(null=True)
    item_ids = ArrayField(models.UUIDField())

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="inventory_request_once")]

class MovementType(models.TextChoices):
    INITIAL = "initial"
    PURCHASE = "purchase"
    CONSUMPTION = "consumption"
    WASTE = "waste"
    ADJUSTMENT = "adjustment"
    MEASUREMENT = "measurement"
    UNIT_CONVERSION = "unit_conversion"
    REMOVAL = "removal"


class MovementSource(models.TextChoices):
    MANUAL = "manual"
    COOKING = "cooking"
    SHOPPING_LIST = "shopping_list"


class StockMovement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    item = models.ForeignKey(InventoryItem, on_delete=models.SET_NULL, null=True, related_name="movements")
    # The stable identifier and label survive deletion of the live lot.
    lot_id = models.UUIDField(editable=False)
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    ingredient_name = models.CharField(max_length=255)
    storage_location = models.CharField(max_length=16, choices=StorageLocation)
    movement_type = models.CharField(max_length=20, choices=MovementType)
    quantity = models.DecimalField(max_digits=14, decimal_places=6, null=True)
    unit = models.CharField(max_length=20, blank=True, choices=RecipeIngredient.Unit)
    unit_system = models.CharField(max_length=8, blank=True, choices=UnitSystem)
    previous_quantity = models.DecimalField(max_digits=14, decimal_places=6, null=True)
    previous_unit = models.CharField(max_length=20, blank=True)
    previous_unit_system = models.CharField(max_length=8, blank=True)
    new_quantity = models.DecimalField(max_digits=14, decimal_places=6, null=True)
    new_unit = models.CharField(max_length=20, blank=True)
    new_unit_system = models.CharField(max_length=8, blank=True)
    description = models.CharField(blank=True, max_length=1000)
    conversion = models.JSONField(default=dict)
    source = models.CharField(max_length=20, choices=MovementSource, default=MovementSource.MANUAL)
    occurred_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-occurred_at", "-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "-occurred_at", "-created_at", "-id"], name="stock_timeline"),
            models.Index(fields=["user", "lot_id", "-occurred_at"], name="stock_lot_history"),
            models.Index(fields=["user", "ingredient", "-occurred_at"], name="stock_food_history"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(movement_type__in=MovementType.values), name="stock_valid_type"),
            models.CheckConstraint(condition=models.Q(quantity__gte=0, previous_quantity__gte=0, new_quantity__gte=0),
                                   name="stock_nonnegative"),
            models.CheckConstraint(condition=models.Q(item=None) | models.Q(item_id=models.F("lot_id")),
                                   name="stock_lot_identity"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Stock history is append-only.")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Stock history is append-only.")


class StockThreshold(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=14, decimal_places=6, validators=[MinValueValidator(0)])
    unit = models.CharField(max_length=20, choices=RecipeIngredient.Unit)
    unit_system = models.CharField(max_length=8, blank=True, choices=UnitSystem)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "ingredient"], name="one_stock_minimum"),
            models.CheckConstraint(condition=models.Q(quantity__gte=0, unit__in=RecipeIngredient.Unit.values,
                                                      unit_system__in=["", *UnitSystem.values]),
                                   name="valid_stock_minimum"),
        ]


class ReminderPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    enabled = models.BooleanField(default=True)
    days_before = ArrayField(models.PositiveSmallIntegerField(), default=default_days, blank=True)
    same_day = models.BooleanField(default=True)
    notify_expired = models.BooleanField(default=False)
    timezone = models.CharField(max_length=64, blank=True)


class ReminderType(models.TextChoices):
    EXPIRING_SOON = "expiring_soon"
    EXPIRES_TODAY = "expires_today"
    EXPIRED = "expired"


class Reminder(models.Model):
    id = models.UUIDField(primary_key=True, editable=False, default=uuid.uuid4)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    item = models.ForeignKey(InventoryItem, on_delete=models.CASCADE, related_name="reminders")
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    expiration_date = models.DateField()
    expiration_type = models.CharField(max_length=16, choices=ExpirationType)
    expiration_date_source = models.CharField(max_length=20, choices=ExpirationSource)
    reminder_type = models.CharField(max_length=20, choices=ReminderType)
    days_before = models.SmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["user", "-created_at", "-id"], name="reminder_inbox")]
        constraints = [
            models.UniqueConstraint(fields=["item", "ingredient", "expiration_date", "expiration_type",
                                            "expiration_date_source", "days_before"], name="one_lot_milestone"),
            models.CheckConstraint(condition=(
                models.Q(reminder_type="expiring_soon", days_before__range=(1, 365)) |
                models.Q(reminder_type="expires_today", days_before=0) |
                models.Q(reminder_type="expired", days_before=-1)
            ), name="inventory_valid_milestone"),
        ]
