from rest_framework import serializers

from .models import UserProfile, WeightHistory


class ProfileSerializer(serializers.ModelSerializer):
    age = serializers.IntegerField(read_only=True)

    class Meta:
        model = UserProfile
        fields = (
            "birth_date", "age", "height_cm", "current_weight_kg", "target_weight_kg",
            "sex", "activity_level", "goal", "meals_per_day", "default_servings",
            "created_at", "updated_at",
        )

    def validate(self, attrs):
        if "user" in self.initial_data or "user_id" in self.initial_data:
            raise serializers.ValidationError({"user": "The account cannot be assigned."})
        return attrs


class WeightHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = WeightHistory
        fields = ("weight_kg", "recorded_at", "created_at")
