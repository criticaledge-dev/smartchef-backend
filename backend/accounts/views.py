from django.db import transaction
from rest_framework import generics
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .serializers import (
    LoginSerializer, LogoutSerializer, RefreshSerializer, RegisterSerializer, UserSerializer,
)


class RegisterView(generics.CreateAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "register"
    serializer_class = RegisterSerializer


class LoginView(TokenObtainPairView):
    throttle_scope = "login"
    serializer_class = LoginSerializer


class RefreshView(TokenRefreshView):
    throttle_scope = "refresh"
    serializer_class = RefreshSerializer


class LogoutView(APIView):
    @transaction.atomic
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data["refresh"])
            if token["user_id"] != str(request.user.pk):
                return Response(status=403)
            OutstandingToken.objects.select_for_update().get(jti=token["jti"], user=request.user)
            token.check_blacklist()
            token.blacklist()
        except (TokenError, OutstandingToken.DoesNotExist):
            raise InvalidToken() from None
        return Response(status=204)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)
