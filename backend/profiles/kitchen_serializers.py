from rest_framework import serializers

from .models import Equipment, KitchenPreferences, MealSchedule


class KitchenSerializer(serializers.ModelSerializer):
    available_equipment = serializers.ListField(
        child=serializers.SlugField(), required=False, allow_null=True, write_only=True
    )

    class Meta:
        model = KitchenPreferences
        fields = (
            "cooking_skill", "max_prep_minutes", "max_cooking_minutes", "daily_budget",
            "currency", "available_equipment", "student_mode", "minimal_cleanup",
            "meal_prep_enabled", "meal_prep_days", "created_at", "updated_at",
        )

    def validate_available_equipment(self, codes):
        if codes is None:
            return None
        if len(codes) != len(set(codes)):
            raise serializers.ValidationError("Duplicate equipment.")
        equipment = list(Equipment.objects.filter(pk__in=codes))
        if len(equipment) != len(codes):
            raise serializers.ValidationError("Unknown equipment code.")
        return equipment

    def validate(self, attrs):
        if set(self.initial_data) - set(self.fields):
            raise serializers.ValidationError("Unknown field or account assignment.")
        if "available_equipment" in attrs:
            attrs["equipment_known"] = attrs["available_equipment"] is not None
            attrs["available_equipment"] = attrs["available_equipment"] or []
        enabled = attrs.get("meal_prep_enabled", getattr(self.instance, "meal_prep_enabled", False))
        if not enabled:
            if attrs.get("meal_prep_days", 1) != 1:
                raise serializers.ValidationError({"meal_prep_days": "Enable meal prep for multiple days."})
            attrs["meal_prep_days"] = 1
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["available_equipment"] = (
            list(instance.available_equipment.values_list("code", flat=True))
            if instance.equipment_known else None
        )
        return data


class ScheduleListSerializer(serializers.ListSerializer):
    def validate(self, rows):
        if not rows:
            return rows
        profile = self.context["profile"]
        if profile is None:
            raise serializers.ValidationError("Create your profile first.")
        if len(rows) != profile.meals_per_day:
            raise serializers.ValidationError("Schedule length must match meals_per_day.")
        for key in ("meal_type", "position"):
            if len({row[key] for row in rows}) != len(rows):
                raise serializers.ValidationError(f"Duplicate {key}.")
        rows.sort(key=lambda row: row["position"])
        times = [row["scheduled_time"] for row in rows]
        if any(first >= second for first, second in zip(times, times[1:])):
            raise serializers.ValidationError("Meal times must strictly increase by position.")
        return rows


class MealSerializer(serializers.ModelSerializer):
    class Meta:
        model = MealSchedule
        fields = ("meal_type", "scheduled_time", "position")
        list_serializer_class = ScheduleListSerializer

    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise serializers.ValidationError("Unknown field or account assignment.")
        return super().to_internal_value(data)
