
from rest_framework_simplejwt.authentication import JWTAuthentication


class CookieJWTAuthentication(JWTAuthentication):
    """JWT authentication that reads the access token from a cookie."""

    def authenticate(self, request):
        """Authenticate a request using the access token cookie.

        Args:
            request (Request): The request with the access token cookie.

        Returns:
            tuple[User, Token] | None: The user and the validated token, or
                None if the cookie is missing.

        Raises:
            InvalidToken: If the token is invalid or expired.
            AuthenticationFailed: If the user does not exist or is inactive.
        """
        raw_token = request.COOKIES.get("access_token")

        if raw_token is None:
            return None

        validated_token = self.get_validated_token(raw_token)

        return self.get_user(validated_token), validated_token
