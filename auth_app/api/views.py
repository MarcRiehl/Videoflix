from django.conf import settings
from rest_framework_simplejwt.views import TokenObtainPairView
from .serializers import EmailTokenObtainPairSerializer, RegistrationSerializer, PasswordResetSerializer, PasswordConfirmSerializer
from rest_framework.views import APIView

from django.db import transaction
from django.utils.http import urlsafe_base64_decode
from django.contrib.auth import get_user_model
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny
from .emails import send_activation_email, send_password_reset_email
from rest_framework_simplejwt.tokens import AccessToken

from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from .utils import (account_activation_token,password_reset_token)


User = get_user_model()


class RegistrationView(APIView):
    """POST /api/register/"""

    permission_classes = [AllowAny]

    def post(self, request):
        """Register a new user and send the activation email.

        Creating the user and sending the email share one transaction, so
        the user is not saved if sending fails.

        Args:
            request (Request): The request with the registration data.

        Returns:
            Response: 201 with the user data and the activation token, or
                400 if the email is already registered.

        Raises:
            ValidationError: If the submitted data is invalid.
        """
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Check if a user with this email already exists before creating one
        email = serializer.validated_data["email"]
        if User.objects.filter(email__iexact=email).exists():
            return Response(
                {"email": ["Registration failed. Please check your details."]},
                status=status.HTTP_400_BAD_REQUEST
            )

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

class ActivationView(APIView):
    """GET /api/activate/<uidb64>/<token>/"""

    permission_classes = [AllowAny]

    def get(self, request, uidb64, token):
        """Activate the account that belongs to the link in the email.

        Args:
            request (Request): The GET request.
            uidb64 (str): Base64 encoded primary key of the user.
            token (str): The activation token from the email.

        Returns:
            Response: 200 if the account was activated, or 400 if the link
                or token is invalid or the account is already active.
        """
        try:
            uid = urlsafe_base64_decode(uidb64).decode()
            user = User.objects.get(pk=uid)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return Response(
                {"message": "Invalid activation link."},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not account_activation_token.check_token(user, token):
            return Response(
                {"message": "Invalid or expired activation token."},
                status=status.HTTP_400_BAD_REQUEST
            )

        if user.is_active:
            return Response(
                {"message": "Account already activated."},
                status=status.HTTP_400_BAD_REQUEST
            )

        user.is_active = True
        user.save(update_fields=["is_active"])

        return Response(
            {"message": "Account successfully activated."},
            status=status.HTTP_200_OK
        )



class LoginView(TokenObtainPairView):
    """POST /api/login/"""

    serializer_class = EmailTokenObtainPairSerializer

    def post(self, request, *args, **kwargs):
        """Log in a user and set the JWTs as HTTP-only cookies.

        Args:
            request (Request): The request with the email and password.
            *args: Additional positional arguments (unused).
            **kwargs: Additional keyword arguments (unused).

        Returns:
            Response: 200 with the user data and the access and refresh
                token cookies, or 401 if the login fails.
        """
        serializer = self.get_serializer(data=request.data)

        try:
            serializer.is_valid(raise_exception=True)
        except Exception:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED
            )

        access = serializer.validated_data["access"]
        refresh = serializer.validated_data["refresh"]

        user = self.get_user_from_token(access)

        response = Response(
            {
                "detail": "Login successfully!",
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "email": user.email
                }
            },
            status=status.HTTP_200_OK
        )

        response.set_cookie(
            key="access_token",
            value=str(access),
            httponly=True,
            secure=not settings.DEBUG,
            samesite="Lax",
            path="/"
        )

        response.set_cookie(
            key="refresh_token",
            value=str(refresh),
            httponly=True,
            secure=not settings.DEBUG,
            samesite="Lax",
            path="/"
        )

        return response

    def get_user_from_token(self, access):
        """Return the user an access token was issued for.

        Args:
            access (str): The encoded access token.

        Returns:
            User: The user stored in the token.

        Raises:
            TokenError: If the token is invalid or expired.
            User.DoesNotExist: If the user does not exist.
        """
        token = AccessToken(str(access))
        return User.objects.get(id=token["user_id"])

class LogoutView(APIView):
    """POST /api/logout/"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        """Log out a user by blacklisting the refresh token.

        Both token cookies are deleted if the logout succeeds.

        Args:
            request (Request): The request with the refresh token cookie.

        Returns:
            Response: 200 if the logout succeeds, or 400 if the refresh
                token is missing, invalid or expired.
        """
        refresh_token = request.COOKIES.get("refresh_token")

        if not refresh_token:
            return Response(
                {"detail": "Refresh token is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            token = RefreshToken(refresh_token)
            token.blacklist()

        except TokenError:
            return Response(
                {"detail": "Invalid or expired refresh token."},
                status=status.HTTP_400_BAD_REQUEST
            )

        response = Response(
            {
                "detail": (
                    "Logout successful! All tokens will be deleted. "
                    "Refresh token is now invalid."
                )
            },
            status=status.HTTP_200_OK
        )

        response.delete_cookie(
            key="access_token",
            path="/",
            samesite="Lax"
        )

        response.delete_cookie(
            key="refresh_token",
            path="/",
            samesite="Lax"
        )

        return response

class CookieTokenRefreshView(APIView):
    """POST /api/token/refresh/"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        """Issue a new access token using the refresh token cookie.

        The refresh token cookie is also replaced if the serializer
        returns a new refresh token.

        Args:
            request (Request): The request with the refresh token cookie.

        Returns:
            Response: 200 with the new access token, also set as a cookie,
                400 if the refresh token is missing, or 401 if it is
                invalid.
        """
        refresh_token = request.COOKIES.get("refresh_token")

        if not refresh_token:
            return Response(
                {"detail": "Refresh token not found!"},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = TokenRefreshSerializer(
            data={"refresh": refresh_token}
        )

        try:
            serializer.is_valid(raise_exception=True)

        except (InvalidToken, TokenError):
            return Response(
                {"detail": "Refresh token invalid!"},
                status=status.HTTP_401_UNAUTHORIZED
            )

        access_token = serializer.validated_data["access"]
        new_refresh = serializer.validated_data.get("refresh")

        response = Response(
            {
                "detail": "Token refreshed",
                "access": str(access_token)
            },
            status=status.HTTP_200_OK
        )

        response.set_cookie(
            key="access_token",
            value=str(access_token),
            httponly=True,
            secure=not settings.DEBUG,
            samesite="Lax",
            path="/"
        )

        if new_refresh:
            response.set_cookie(
                key="refresh_token",
                value=str(new_refresh),
                httponly=True,
                secure=not settings.DEBUG,
                samesite="Lax",
                path="/"
            )

        return response

class PasswordResetView(APIView):
    """POST /api/password_reset/"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        """Send a password reset email to an active user.

        The response is the same whether or not the user exists, so it
        does not reveal which emails are registered.

        Args:
            request (Request): The request with the email address.

        Returns:
            Response: 200 with a confirmation message.

        Raises:
            ValidationError: If the submitted data is invalid.
        """
        serializer = PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]

        user = User.objects.filter(
            email__iexact=email,
            is_active=True
        ).first()

        if user:
            send_password_reset_email(user)

        return Response(
            {
                "detail": "An email has been sent to reset your password."
            },
            status=status.HTTP_200_OK
        )

class PasswordConfirmView(APIView):
    """POST /api/password_confirm/<uidb64>/<token>/"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, uidb64, token):
        """Set a new password using the link in the reset email.

        Args:
            request (Request): The request with the new password.
            uidb64 (str): Base64 encoded primary key of the user.
            token (str): The password reset token from the email.

        Returns:
            Response: 200 if the password was changed, or 400 if the link
                or token is invalid.

        Raises:
            ValidationError: If the submitted passwords are invalid.
        """
        try:
            uid = urlsafe_base64_decode(uidb64).decode()
            user = User.objects.get(pk=uid, is_active=True)

        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return Response(
                {"detail": "Invalid password reset link."},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not password_reset_token.check_token(user, token):
            return Response(
                {"detail": "Invalid or expired reset token."},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = PasswordConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])

        return Response(
            {"detail": "Password successfully reset."},
            status=status.HTTP_200_OK
        )


