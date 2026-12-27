from rest_framework import serializers

from .models import ScientificReference
from .services.constants import METHODS


class SettingsSerializer(serializers.Serializer):
    preferred_energy_method = serializers.ChoiceField(choices=METHODS)

    def validate(self, attrs):
        if set(self.initial_data) - set(self.fields):
            raise serializers.ValidationError("Only preferred_energy_method can be set.")
        return attrs


class ReferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScientificReference
        exclude = ("id",)
