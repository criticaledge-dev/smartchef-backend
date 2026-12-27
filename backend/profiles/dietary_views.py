from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from nutrition.services.history import history_headers

from .dietary import dietary_options
from .dietary_serializers import DietarySerializer
from .models import DietaryPreferences


class DietaryOptionsView(APIView):
    def get(self, request):
        return Response(dietary_options())


class DietaryView(APIView):
    def get(self, request):
        preferences = DietaryPreferences.objects.filter(user=request.user).first()
        if preferences is None:
            raise NotFound("Dietary preferences not found.")
        return Response(DietarySerializer(preferences).data)

    @transaction.atomic
    def post(self, request):
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if DietaryPreferences.objects.filter(user=request.user).exists():
            raise ValidationError("Dietary preferences already exist. Use PATCH.")
        serializer = DietarySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=201, headers=history_headers(request.user, "dietary_changed"))

    @transaction.atomic
    def patch(self, request):
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        try:
            preferences = DietaryPreferences.objects.select_for_update().get(user=request.user)
        except DietaryPreferences.DoesNotExist:
            raise NotFound("Dietary preferences not found.") from None
        serializer = DietarySerializer(preferences, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, headers=history_headers(request.user, "dietary_changed"))
