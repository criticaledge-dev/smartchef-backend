from rest_framework import generics
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from profiles.models import UserProfile

from .models import NutritionSettings, ScientificReference
from .serializers import ReferenceSerializer, SettingsSerializer
from .services.constants import (
    ACTIVITY_MAPPING, ASSUMPTIONS, DEFAULT_METHOD, FORMULA_VERSION, LIMITATIONS,
    METHODS, MULTIPLIERS, REFERENCES, WARNINGS,
)
from .services.energy import calculate_energy


def preferred_method(user):
    return NutritionSettings.objects.filter(user=user).values_list(
        "preferred_energy_method", flat=True
    ).first() or DEFAULT_METHOD


class EnergyView(APIView):
    def get(self, request):
        try:
            profile = UserProfile.objects.get(user=request.user)
        except UserProfile.DoesNotExist:
            raise NotFound("Create a profile at /api/v1/profile/ before calculating energy.") from None
        try:
            result = calculate_energy(
                age=profile.age, sex=profile.sex, height_cm=profile.height_cm,
                weight_kg=profile.current_weight_kg, activity_level=profile.activity_level,
                method=preferred_method(request.user),
            )
        except ValueError as error:
            raise ValidationError({"detail": str(error)}) from None
        return Response(result)


class SettingsView(APIView):
    def get(self, request):
        return Response({"preferred_energy_method": preferred_method(request.user)})

    def patch(self, request):
        serializer = SettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        NutritionSettings.objects.update_or_create(user=request.user, defaults=serializer.validated_data)
        return Response(serializer.data)


class PublicReadOnly:
    authentication_classes = []
    permission_classes = [AllowAny]


class ReferenceList(PublicReadOnly, generics.ListAPIView):
    queryset = ScientificReference.objects.all()
    serializer_class = ReferenceSerializer


class ReferenceDetail(PublicReadOnly, generics.RetrieveAPIView):
    queryset = ScientificReference.objects.all()
    serializer_class = ReferenceSerializer
    lookup_field = "slug"


class MethodsView(PublicReadOnly, APIView):
    def get(self, request):
        return Response({
            "default": DEFAULT_METHOD,
            "methods": METHODS,
            "formula_version": FORMULA_VERSION,
            "reference_slugs": REFERENCES,
            "activity_mapping": ACTIVITY_MAPPING,
            "activity_multipliers": MULTIPLIERS,
            "assumptions": ASSUMPTIONS,
            "limitations": LIMITATIONS,
            "warnings": WARNINGS,
        })
