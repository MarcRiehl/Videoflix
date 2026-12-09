from rest_framework_simplejwt.views import TokenObtainPairView
from .serializers import EmailTokenObtainPairSerializer, RegistrationSerializer
from rest_framework.views import APIView

from django.db import transaction
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny
from .emails import send_activation_email



class RegistrationView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            user = serializer.save()

            uid, token = send_activation_email(user)

        return Response(
            {
                "user": {
                    "id": user.id,
                    "email": user.email
                },
                "token": token
            },
            status=status.HTTP_201_CREATED
        )

class LoginView(TokenObtainPairView):
    serializer_class = EmailTokenObtainPairSerializer