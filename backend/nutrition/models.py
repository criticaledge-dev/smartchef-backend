from django.conf import settings
from django.db import models

from .services.constants import DEFAULT_METHOD, METHODS


class ScientificReference(models.Model):
    slug = models.SlugField(unique=True)
    title = models.CharField(max_length=300)
    authors = models.TextField()
    publication_year = models.PositiveSmallIntegerField(blank=True, null=True)
    publisher = models.CharField(max_length=200)
    doi = models.CharField(max_length=200, blank=True)
    url = models.URLField(max_length=500)
    description = models.TextField()
    limitations = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]


class NutritionSettings(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    preferred_energy_method = models.CharField(max_length=24, choices=METHODS, default=DEFAULT_METHOD)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(preferred_energy_method__in=list(METHODS)),
                name="valid_energy_method",
            )
        ]
