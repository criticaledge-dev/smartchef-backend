from rest_framework import serializers

from .models import NutritionSettings, ScientificReference
from .services.macros import checked_values, nutrient_fields


class SettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = NutritionSettings
        fields = (
            "preferred_energy_method", "calorie_mode", "manual_calories", "macro_mode", "macro_preset",
            *nutrient_fields("percentage"), *nutrient_fields("grams"),
        )
        extra_kwargs = {"macro_preset": {"allow_blank": False}}

    def validate(self, attrs):
        if set(self.initial_data) - set(self.fields):
            raise serializers.ValidationError("Unknown field or account assignment.")
        if not attrs:
            raise serializers.ValidationError("Provide at least one setting.")
        merged = {key: attrs.get(key, getattr(self.instance, key)) for key in self.fields}
        if merged["calorie_mode"] == "manual" and merged["manual_calories"] is None:
            raise serializers.ValidationError({"manual_calories": "Required in manual mode."})
        if merged["macro_mode"] == "preset" and not merged["macro_preset"]:
            raise serializers.ValidationError({"macro_preset": "Select a preset."})
        for unit in ("percentage", "grams"):
            values = [merged[key] for key in nutrient_fields(unit)]
            if merged["macro_mode"] == "custom_" + unit or any(v is not None for v in values):
                try:
                    checked_values(values, unit)
                except ValueError as error:
                    raise serializers.ValidationError({unit: str(error)}) from None
        return attrs


class ReferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScientificReference
        exclude = ("id",)
