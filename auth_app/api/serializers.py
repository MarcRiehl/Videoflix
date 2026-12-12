import re

from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers


User = get_user_model()

class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    username_field = "email"

class RegistrationSerializer(serializers.ModelSerializer):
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
        if attrs["password"] != attrs["confirmed_password"]:
            raise serializers.ValidationError({
                "confirmed_password": "Passwords do not match."
            })

        return attrs

    def generate_username(self, email):
        """Build a unique username from the local part of the email."""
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
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.lower()

class PasswordConfirmSerializer(serializers.Serializer):
    new_password = serializers.CharField(
        write_only=True,
        validators=[validate_password]
    )

    confirm_password = serializers.CharField(
        write_only=True
    )

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })

        return attrs


