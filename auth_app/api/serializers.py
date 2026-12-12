import re

from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers


User = get_user_model()

class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Create a JWT pair from an email and password."""

    username_field = "email"

class RegistrationSerializer(serializers.ModelSerializer):
    """Validate registration data and create an inactive user."""

    password = serializers.CharField(
        write_only=True,
        validators=[validate_password]
    )

    confirmed_password = serializers.CharField(
        write_only=True
    )

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "password",
            "confirmed_password"
        ]
        read_only_fields = ["id"]
        # Existing users are checked in RegistrationView
        extra_kwargs = {"email": {"validators": []}}

    def validate(self, attrs):
        """Check that both passwords match.

        Args:
            attrs (dict): The validated field values.

        Returns:
            dict: The unchanged field values.

        Raises:
            serializers.ValidationError: If password and
                confirmed_password differ.
        """
        if attrs["password"] != attrs["confirmed_password"]:
            raise serializers.ValidationError({
                "confirmed_password": "Passwords do not match."
            })

        return attrs

    def generate_username(self, email):
        """Build a unique username from the local part of the email.

        Characters that are not allowed in usernames are removed. If the
        name is already taken, a number is appended.

        Args:
            email (str): The email address of the new user.

        Returns:
            str: A username that is not used yet.
        """
        base = re.sub(r"[^\w.@+-]", "", email.split("@")[0]) or "user"
        max_length = User._meta.get_field("username").max_length
        username = base[:max_length]
        counter = 1

        while User.objects.filter(username__iexact=username).exists():
            suffix = str(counter)
            username = f"{base[:max_length - len(suffix)]}{suffix}"
            counter += 1

        return username

    def create(self, validated_data):
        """Create an inactive user with a generated username.

        The email is stored in lowercase.

        Args:
            validated_data (dict): The validated registration data.

        Returns:
            User: The created user, inactive until the account is activated.
        """
        validated_data.pop("confirmed_password")

        email = validated_data["email"].lower()
        username = self.generate_username(email)

        user = User.objects.create_user(
            username=username,
            email=email,
            password=validated_data["password"],
            is_active=False
        )

        return user


class PasswordResetSerializer(serializers.Serializer):
    """Validate the email address of a password reset request."""

    email = serializers.EmailField()

    def validate_email(self, value):
        """Convert the email address to lowercase.

        Args:
            value (str): The submitted email address.

        Returns:
            str: The email address in lowercase.
        """
        return value.lower()

class PasswordConfirmSerializer(serializers.Serializer):
    """Validate the new password of a password reset."""

    new_password = serializers.CharField(
        write_only=True,
        validators=[validate_password]
    )

    confirm_password = serializers.CharField(
        write_only=True
    )

    def validate(self, attrs):
        """Check that both passwords match.

        Args:
            attrs (dict): The validated field values.

        Returns:
            dict: The unchanged field values.

        Raises:
            serializers.ValidationError: If new_password and
                confirm_password differ.
        """
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })

        return attrs


