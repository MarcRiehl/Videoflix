from rest_framework_simplejwt.views import TokenObtainPairView
from .serializers import EmailTokenObtainPairSerializer
from rest_framework.views import APIView


class RegistrationView(APIView):
    pass

class LoginView(TokenObtainPairView):
    serializer_class = EmailTokenObtainPairSerializer