from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .kitchen_serializers import KitchenSerializer, MealSerializer
from .models import CookingSkill, Currency, Equipment, KitchenPreferences, MealSchedule, MealType, UserProfile


class KitchenOptionsView(APIView):
    def get(self, request):
        return Response({
            "cooking_skills": CookingSkill.values,
            "equipment": list(Equipment.objects.values_list("code", flat=True)),
            "meal_types": MealType.values,
            "currencies": Currency.values,
        })


class KitchenView(APIView):
    def get_preferences(self, user, *, lock=False):
        queryset = KitchenPreferences.objects
        if lock:
            queryset = queryset.select_for_update()
        try:
            return queryset.get(user=user)
        except KitchenPreferences.DoesNotExist:
            raise NotFound("Kitchen preferences not found.") from None

    def get(self, request):
        return Response(KitchenSerializer(self.get_preferences(request.user)).data)

    @transaction.atomic
    def post(self, request):
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if KitchenPreferences.objects.filter(user=request.user).exists():
            raise ValidationError("Kitchen preferences already exist. Use PATCH.")
        serializer = KitchenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=201)

    @transaction.atomic
    def patch(self, request):
        preferences = self.get_preferences(request.user, lock=True)
        serializer = KitchenSerializer(preferences, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class MealScheduleView(APIView):
    def get(self, request):
        rows = MealSchedule.objects.filter(user=request.user)
        return Response(MealSerializer(rows, many=True).data)

    @transaction.atomic
    def put(self, request):
        # Profile PATCH takes the same lock before validating meals_per_day.
        profile = UserProfile.objects.select_for_update().filter(user=request.user).first()
        serializer = MealSerializer(
            data=request.data, many=True, max_length=6, context={"profile": profile}
        )
        serializer.is_valid(raise_exception=True)
        if profile is not None:
            MealSchedule.objects.filter(user=request.user).delete()
            MealSchedule.objects.bulk_create([
                MealSchedule(user=request.user, **row) for row in serializer.validated_data
            ])
        return Response(serializer.data)
