from decimal import Decimal

from rest_framework import serializers

from profiles.models import MealType

from .services.target_constants import MAX_CALORIES


class StrictInput(serializers.Serializer):
    def validate(self, attrs):
        if set(self.initial_data) - set(self.fields):
            raise serializers.ValidationError("Unknown fields or user assignment.")
        return attrs


class ShareInput(serializers.Serializer):
    meal_type = serializers.ChoiceField(choices=MealType.choices)
    percentage = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0.01"), max_value=100)


class DistributionInput(StrictInput):
    mode = serializers.ChoiceField(choices=("automatic", "custom"))
    meals = ShareInput(many=True, required=False, max_length=6)

    def validate(self, attrs):
        super().validate(attrs)
        meals = attrs.get("meals", [])
        if attrs["mode"] == "automatic" and meals:
            raise serializers.ValidationError("Omit meals when switching to automatic.")
        if attrs["mode"] == "custom" and not meals:
            raise serializers.ValidationError("Supply all meal percentages.")
        if len({row["meal_type"] for row in meals}) != len(meals):
            raise serializers.ValidationError("Duplicate meal type.")
        return attrs


class TrainingInput(StrictInput):
    training_days = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=7), max_length=7
    )
    calorie_cycling_enabled = serializers.BooleanField(default=False)
    training_day_extra_kcal = serializers.DecimalField(
        max_digits=6, decimal_places=2, min_value=Decimal("0.01"), max_value=MAX_CALORIES,
        allow_null=True, default=None,
    )

    def validate_training_days(self, days):
        if len(set(days)) != len(days):
            raise serializers.ValidationError("Duplicate weekday.")
        return sorted(days)
