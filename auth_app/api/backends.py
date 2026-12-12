from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model


class EmailBackend(ModelBackend):
    """Authentication backend that logs in users by email."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        """Authenticate a user by email and password.

        Args:
            request (HttpRequest | None): The current request (unused).
            username (str | None): Used as the email if no "email" keyword
                argument is given.
            password (str | None): The password to check.
            **kwargs: Additional credentials; "email" is used if given.

        Returns:
            User | None: The user, or None if the user does not exist, the
                password is wrong or the account is inactive.
        """
        User = get_user_model()
        email = kwargs.get("email", username)

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user

        return None


class UsernameBackend(ModelBackend):
    """Authentication backend that logs in users by username."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        """Authenticate a user by username and password.

        Args:
            request (HttpRequest | None): The current request (unused).
            username (str | None): The username to look up.
            password (str | None): The password to check.
            **kwargs: Additional credentials (unused).

        Returns:
            User | None: The user, or None if the user does not exist, the
                password is wrong or the account is inactive.
        """
        User = get_user_model()

        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user

        return None
