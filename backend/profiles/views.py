from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import UserProfile, WeightHistory
from .serializers import ProfileSerializer, WeightHistorySerializer


class ProfileView(APIView):
    def get_profile(self, user, *, lock=False):
        profiles = UserProfile.objects
        if lock:
            profiles = profiles.select_for_update()
        try:
            return profiles.get(user=user)
        except UserProfile.DoesNotExist:
            raise NotFound("Profile not found. Create a profile with POST first.") from None

    def get(self, request):
        return Response(ProfileSerializer(self.get_profile(request.user)).data)

    @transaction.atomic
    def post(self, request):
        serializer = ProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Lock the account because no profile row exists yet on the first POST.
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if UserProfile.objects.filter(user=request.user).exists():
            raise ValidationError({"detail": "Profile already exists. Use PATCH."})
        serializer.save(user=request.user)
        return Response(serializer.data, status=201)

    @transaction.atomic
    def patch(self, request):
        profile = self.get_profile(request.user, lock=True)
        serializer = ProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class WeightHistoryView(ListAPIView):
    serializer_class = WeightHistorySerializer

    def get_queryset(self):
        return WeightHistory.objects.filter(user=self.request.user)
