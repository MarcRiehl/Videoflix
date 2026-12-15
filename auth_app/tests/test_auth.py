from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from auth_app.api.authentication import CookieJWTAuthentication
from auth_app.api.tasks import (
    MAIL_QUEUE,
    MAIL_RETRY_INTERVALS,
    enqueue_email_job,
    send_activation_email_job,
    send_password_reset_email_job,
)
from auth_app.api.serializers import (
    PasswordConfirmSerializer,
    RegistrationSerializer,
)
from auth_app.api.utils import account_activation_token, password_reset_token


User = get_user_model()

VALID_PASSWORD = "Str0ng!Passw0rd"
NEW_PASSWORD = "N3w!SecurePassw0rd"


def create_user(email="user@example.com", password=VALID_PASSWORD,
                is_active=True, username="testuser"):
    """Create a user for tests."""
    return User.objects.create_user(
        username=username,
        email=email,
        password=password,
        is_active=is_active,
    )


def encode_uid(user):
    """Return the base64 encoded primary key of a user."""
    return urlsafe_base64_encode(force_bytes(user.pk))


def run_email_job_now(job, user_id):
    """Run an email job directly instead of queueing it."""
    job(user_id)


class SyncEmailJobsMixin:
    """Run email jobs directly, so tests can check mail.outbox."""

    def setUp(self):
        super().setUp()
        patcher = patch(
            "auth_app.api.views.enqueue_email_job",
            side_effect=run_email_job_now,
        )
        self.mock_enqueue_email = patcher.start()
        self.addCleanup(patcher.stop)


class RegistrationSerializerTests(TestCase):
    """Tests for the registration serializer."""

    def test_valid_data(self):
        """Valid data is accepted."""
        serializer = RegistrationSerializer(data={
            "email": "new@example.com",
            "password": VALID_PASSWORD,
            "confirmed_password": VALID_PASSWORD,
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_passwords_do_not_match(self):
        """Passwords that do not match are rejected."""
        serializer = RegistrationSerializer(data={
            "email": "new@example.com",
            "password": VALID_PASSWORD,
            "confirmed_password": "Other!Passw0rd",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("confirmed_password", serializer.errors)

    def test_weak_password_rejected(self):
        """A weak password is rejected."""
        serializer = RegistrationSerializer(data={
            "email": "new@example.com",
            "password": "123",
            "confirmed_password": "123",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("password", serializer.errors)

    def test_create_user_inactive_with_lowercase_email(self):
        """The user is created inactive with a lowercase email."""
        serializer = RegistrationSerializer(data={
            "email": "New.User@Example.com",
            "password": VALID_PASSWORD,
            "confirmed_password": VALID_PASSWORD,
        })
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        self.assertEqual(user.email, "new.user@example.com")
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password(VALID_PASSWORD))

    def create_via_serializer(self, email):
        serializer = RegistrationSerializer(data={
            "email": email,
            "password": VALID_PASSWORD,
            "confirmed_password": VALID_PASSWORD,
        })
        serializer.is_valid(raise_exception=True)
        return serializer.save()

    def test_username_from_email_local_part(self):
        """The username is the lowercase local part of the email."""
        user = self.create_via_serializer("Max.Mustermann@example.com")

        self.assertEqual(user.username, "max.mustermann")

    def test_username_gets_counter_when_taken(self):
        """A number is appended if the username is taken."""
        first = self.create_via_serializer("max@example.com")
        second = self.create_via_serializer("max@other.com")
        third = self.create_via_serializer("max@third.com")

        self.assertEqual(first.username, "max")
        self.assertEqual(second.username, "max1")
        self.assertEqual(third.username, "max2")

    def test_username_counter_case_insensitive(self):
        """Taken usernames are detected regardless of case."""
        create_user(email="existing@example.com", username="Max")

        user = self.create_via_serializer("max@example.com")

        self.assertEqual(user.username, "max1")

    def test_username_strips_invalid_characters(self):
        """Invalid characters are removed from the username."""
        user = self.create_via_serializer("max!#mustermann@example.com")

        self.assertEqual(user.username, "maxmustermann")

    def test_username_respects_max_length(self):
        """The username with its number fits the maximum length."""
        max_length = User._meta.get_field("username").max_length
        local_part = "a" * (max_length + 20)
        create_user(email="long@example.com", username="a" * max_length)

        username = RegistrationSerializer().generate_username(
            f"{local_part}@example.com"
        )

        self.assertEqual(len(username), max_length)
        self.assertEqual(username, "a" * (max_length - 1) + "1")

    def test_username_fallback_when_local_part_empty(self):
        """The username is "user" if no valid characters remain."""
        username = RegistrationSerializer().generate_username(
            "!!!@example.com"
        )

        self.assertEqual(username, "user")

    def test_password_not_in_output(self):
        """The serializer output contains no passwords."""
        serializer = RegistrationSerializer(data={
            "email": "new@example.com",
            "password": VALID_PASSWORD,
            "confirmed_password": VALID_PASSWORD,
        })
        serializer.is_valid(raise_exception=True)
        serializer.save()

        self.assertNotIn("password", serializer.data)
        self.assertNotIn("confirmed_password", serializer.data)


class PasswordConfirmSerializerTests(TestCase):
    """Tests for the password confirm serializer."""

    def test_valid_data(self):
        """Valid data is accepted."""
        serializer = PasswordConfirmSerializer(data={
            "new_password": NEW_PASSWORD,
            "confirm_password": NEW_PASSWORD,
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_passwords_do_not_match(self):
        """Passwords that do not match are rejected."""
        serializer = PasswordConfirmSerializer(data={
            "new_password": NEW_PASSWORD,
            "confirm_password": "Other!Passw0rd",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("confirm_password", serializer.errors)

    def test_weak_password_rejected(self):
        """A weak password is rejected."""
        serializer = PasswordConfirmSerializer(data={
            "new_password": "abc",
            "confirm_password": "abc",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("new_password", serializer.errors)


class RegistrationViewTests(SyncEmailJobsMixin, TestCase):
    """Tests for the registration endpoint."""

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.url = reverse("register")
        self.payload = {
            "email": "new@example.com",
            "password": VALID_PASSWORD,
            "confirmed_password": VALID_PASSWORD,
        }

    def test_register_success(self):
        """Registration creates an inactive user and returns a token."""
        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(email="new@example.com")
        self.assertFalse(user.is_active)
        self.assertEqual(response.data["user"]["id"], user.id)
        self.assertEqual(response.data["user"]["email"], user.email)
        self.assertEqual(user.username, "new")
        self.assertTrue(
            account_activation_token.check_token(
                user, response.data["token"]
            )
        )

    def test_register_sends_activation_email(self):
        """Registration sends one activation email to the user."""
        self.client.post(self.url, self.payload, format="json")

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["new@example.com"])
        self.assertIn("/pages/auth/activate.html?uid=", mail.outbox[0].body)

    def test_activation_link_matches_frontend(self):
        """The email links to the frontend page with uid and token."""
        response = self.client.post(self.url, self.payload, format="json")

        user = User.objects.get(email="new@example.com")
        expected = (
            f"{settings.FRONTEND_URL}/pages/auth/activate.html"
            f"?uid={encode_uid(user)}&token={response.data['token']}"
        )
        email = mail.outbox[0]
        self.assertIn(expected, email.body)
        self.assertIn(
            f'href="{expected.replace("&", "&amp;")}"',
            email.alternatives[0][0],
        )

    def test_activation_email_greets_username(self):
        """The activation email greets the user by username."""
        self.client.post(self.url, self.payload, format="json")

        email = mail.outbox[0]
        html_content = email.alternatives[0][0]
        self.assertIn("Hello new,", email.body)
        self.assertIn("<p>Hello new,</p>", html_content)

    def test_activation_email_uses_templates(self):
        """The activation email is built from the text and HTML templates."""
        self.client.post(self.url, self.payload, format="json")

        email = mail.outbox[0]
        html_content, mimetype = email.alternatives[0]
        self.assertEqual(email.subject, "Activate your Videoflix account")
        self.assertEqual(mimetype, "text/html")
        self.assertTrue(email.body.startswith("Hello new,"))
        self.assertNotIn("&amp;", email.body)
        self.assertIn(">Activate account</a>", html_content)
        self.assertIn(f'src="{settings.LOGO_URL}"', html_content)

    def test_register_duplicate_email(self):
        """A registered email returns 400 and sends no email."""
        create_user(email="new@example.com")

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["email"],
            ["Registration failed. Please check your details."],
        )
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_register_duplicate_email_case_insensitive(self):
        """A registered email is detected regardless of case."""
        create_user(email="new@example.com")
        self.payload["email"] = "NEW@Example.com"

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_register_duplicate_inactive_user(self):
        """The email of an inactive user cannot be registered again."""
        create_user(email="new@example.com", is_active=False)

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(User.objects.count(), 1)

    def test_serializer_does_not_check_existing_user(self):
        """The serializer itself accepts an already registered email."""
        create_user(email="new@example.com")
        serializer = RegistrationSerializer(data=self.payload)

        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_register_password_mismatch(self):
        """Passwords that do not match return 400 and create no user."""
        self.payload["confirmed_password"] = "Other!Passw0rd"

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.exists())

    def test_register_missing_fields(self):
        """Missing fields return 400 with an error for each field."""
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("email", response.data)
        self.assertIn("password", response.data)
        self.assertIn("confirmed_password", response.data)

    def test_register_invalid_email(self):
        """An invalid email address returns 400."""
        self.payload["email"] = "not-an-email"

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_register_queues_activation_email(self):
        """Registration queues the activation email job for the user."""
        self.client.post(self.url, self.payload, format="json")

        user = User.objects.get(email="new@example.com")
        self.mock_enqueue_email.assert_called_once_with(
            send_activation_email_job, user.pk
        )

    def test_register_duplicate_queues_no_email(self):
        """A rejected registration queues no email job."""
        create_user(email="new@example.com")

        self.client.post(self.url, self.payload, format="json")

        self.mock_enqueue_email.assert_not_called()


class ActivationViewTests(TestCase):
    """Tests for the account activation endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.user = create_user(is_active=False)

    def get_url(self, uidb64, token):
        return reverse("activate", args=[uidb64, token])

    def test_activate_success(self):
        """A valid link activates the account."""
        token = account_activation_token.make_token(self.user)

        response = self.client.get(
            self.get_url(encode_uid(self.user), token)
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_activate_invalid_token(self):
        """An invalid token returns 400 and activates nothing."""
        response = self.client.get(
            self.get_url(encode_uid(self.user), "invalid-token")
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_activate_invalid_uid(self):
        """An invalid uid returns 400."""
        token = account_activation_token.make_token(self.user)

        response = self.client.get(self.get_url("invalid", token))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_activate_unknown_user(self):
        """The uid of an unknown user returns 400."""
        token = account_activation_token.make_token(self.user)
        uidb64 = urlsafe_base64_encode(force_bytes(999999))

        response = self.client.get(self.get_url(uidb64, token))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_activate_link_only_works_once(self):
        """An activation link cannot be used twice."""
        token = account_activation_token.make_token(self.user)
        url = self.get_url(encode_uid(self.user), token)

        first = self.client.get(url)
        second = self.client.get(url)

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_activate_already_active_user(self):
        """Activating an active account returns 400."""
        active_user = create_user(
            email="active@example.com", username="active"
        )
        token = account_activation_token.make_token(active_user)

        response = self.client.get(
            self.get_url(encode_uid(active_user), token)
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["message"], "Account already activated."
        )


class LoginViewTests(TestCase):
    """Tests for the login endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("login")
        self.user = create_user()

    def test_login_success(self):
        """A valid login returns the user data."""
        response = self.client.post(
            self.url,
            {"email": "user@example.com", "password": VALID_PASSWORD},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["detail"], "Login successfully!")
        self.assertEqual(response.data["user"]["id"], self.user.id)
        self.assertEqual(response.data["user"]["email"], self.user.email)
        self.assertEqual(
            response.data["user"]["username"], self.user.username
        )

    def test_login_sets_httponly_cookies(self):
        """The login sets both tokens as HTTP-only cookies."""
        response = self.client.post(
            self.url,
            {"email": "user@example.com", "password": VALID_PASSWORD},
            format="json",
        )

        for name in ("access_token", "refresh_token"):
            self.assertIn(name, response.cookies)
            self.assertTrue(response.cookies[name]["httponly"])
            self.assertEqual(response.cookies[name]["samesite"], "Lax")

        access = AccessToken(response.cookies["access_token"].value)
        self.assertEqual(int(access["user_id"]), self.user.id)

    def test_login_tokens_not_in_body(self):
        """The tokens are not part of the response body."""
        response = self.client.post(
            self.url,
            {"email": "user@example.com", "password": VALID_PASSWORD},
            format="json",
        )

        self.assertNotIn("access", response.data)
        self.assertNotIn("refresh", response.data)

    def test_login_wrong_password(self):
        """A wrong password returns 401 and sets no access token."""
        response = self.client.post(
            self.url,
            {"email": "user@example.com", "password": "Wrong!Passw0rd"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn("access_token", response.cookies)

    def test_login_unknown_email(self):
        """An unknown email returns 401."""
        response = self.client.post(
            self.url,
            {"email": "nobody@example.com", "password": VALID_PASSWORD},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_login_inactive_user(self):
        """An inactive user cannot log in."""
        create_user(
            email="inactive@example.com",
            username="inactive",
            is_active=False,
        )

        response = self.client.post(
            self.url,
            {"email": "inactive@example.com", "password": VALID_PASSWORD},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_login_missing_fields(self):
        """Missing login data returns 401."""
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class LogoutViewTests(TestCase):
    """Tests for the logout endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("logout")
        self.user = create_user()
        self.refresh = RefreshToken.for_user(self.user)

    def test_logout_success(self):
        """Logout with a valid refresh token returns 200."""
        self.client.cookies["refresh_token"] = str(self.refresh)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_logout_deletes_cookies(self):
        """Logout deletes both token cookies."""
        self.client.cookies["access_token"] = str(self.refresh.access_token)
        self.client.cookies["refresh_token"] = str(self.refresh)

        response = self.client.post(self.url)

        for name in ("access_token", "refresh_token"):
            self.assertEqual(response.cookies[name].value, "")
            self.assertEqual(response.cookies[name]["max-age"], 0)

    def test_logout_blacklists_refresh_token(self):
        """The refresh token cannot be used after the logout."""
        self.client.cookies["refresh_token"] = str(self.refresh)
        self.client.post(self.url)

        self.client.cookies["refresh_token"] = str(self.refresh)
        response = self.client.post(reverse("token_refresh"))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_without_cookie(self):
        """Logout without a refresh token cookie returns 400."""
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_logout_invalid_token(self):
        """Logout with an invalid refresh token returns 400."""
        self.client.cookies["refresh_token"] = "invalid-token"

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_logout_twice_with_same_token(self):
        """A second logout with the same token returns 400."""
        self.client.cookies["refresh_token"] = str(self.refresh)
        self.client.post(self.url)

        self.client.cookies["refresh_token"] = str(self.refresh)
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class CookieTokenRefreshViewTests(TestCase):
    """Tests for the token refresh endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("token_refresh")
        self.user = create_user()
        self.refresh = RefreshToken.for_user(self.user)

    def test_refresh_success(self):
        """A valid refresh token returns and sets a new access token."""
        self.client.cookies["refresh_token"] = str(self.refresh)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["detail"], "Token refreshed")
        self.assertIn("access", response.data)
        self.assertEqual(
            response.cookies["access_token"].value, response.data["access"]
        )
        self.assertTrue(response.cookies["access_token"]["httponly"])

    def test_refresh_rotates_refresh_token(self):
        """A refresh also sets a new refresh token."""
        self.client.cookies["refresh_token"] = str(self.refresh)

        response = self.client.post(self.url)

        self.assertIn("refresh_token", response.cookies)
        self.assertNotEqual(
            response.cookies["refresh_token"].value, str(self.refresh)
        )

    def test_old_refresh_token_invalid_after_rotation(self):
        """The old refresh token returns 401 after the rotation."""
        self.client.cookies["refresh_token"] = str(self.refresh)
        self.client.post(self.url)

        self.client.cookies["refresh_token"] = str(self.refresh)
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_refresh_without_cookie(self):
        """A refresh without a cookie returns 400."""
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_refresh_invalid_token(self):
        """An invalid refresh token returns 401."""
        self.client.cookies["refresh_token"] = "invalid-token"

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_refresh_with_access_token_fails(self):
        """An access token cannot be used as a refresh token."""
        self.client.cookies["refresh_token"] = str(self.refresh.access_token)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class PasswordResetViewTests(SyncEmailJobsMixin, TestCase):
    """Tests for the password reset endpoint."""

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.url = reverse("password_reset")
        self.user = create_user()

    def test_reset_sends_email(self):
        """A reset request sends one email with the reset link."""
        response = self.client.post(
            self.url, {"email": "user@example.com"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["user@example.com"])
        self.assertIn(
            "/pages/auth/confirm_password.html?uid=", mail.outbox[0].body
        )

    def test_reset_link_matches_frontend_and_is_valid(self):
        """The email links to the frontend page with a valid token."""
        self.client.post(
            self.url, {"email": "user@example.com"}, format="json"
        )

        body = mail.outbox[0].body
        link = next(
            line for line in body.splitlines()
            if "confirm_password.html" in line
        ).strip()
        query = parse_qs(urlparse(link).query)

        self.assertTrue(link.startswith(
            f"{settings.FRONTEND_URL}/pages/auth/confirm_password.html?"
        ))
        self.assertEqual(query["uid"], [encode_uid(self.user)])
        self.assertTrue(
            password_reset_token.check_token(self.user, query["token"][0])
        )

    def test_reset_email_uses_templates(self):
        """The reset email is built from the text and HTML templates."""
        self.client.post(
            self.url, {"email": "user@example.com"}, format="json"
        )

        email = mail.outbox[0]
        html_content, mimetype = email.alternatives[0]
        link = next(
            line.strip() for line in email.body.splitlines()
            if "confirm_password.html" in line
        )
        self.assertEqual(email.subject, "Reset your Videoflix password")
        self.assertEqual(mimetype, "text/html")
        self.assertTrue(email.body.startswith("Hello testuser,"))
        self.assertIn("<p>Hello testuser,</p>", html_content)
        self.assertNotIn("&amp;", email.body)
        self.assertIn(f'href="{link.replace("&", "&amp;")}"', html_content)
        self.assertIn(f'src="{settings.LOGO_URL}"', html_content)

    def test_reset_email_case_insensitive(self):
        """The user is found regardless of the case of the email."""
        response = self.client.post(
            self.url, {"email": "USER@Example.com"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_unknown_email_same_response(self):
        """An unknown email returns 200 but sends no email."""
        response = self.client.post(
            self.url, {"email": "nobody@example.com"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_inactive_user_no_email(self):
        """An inactive user gets no reset email."""
        create_user(
            email="inactive@example.com",
            username="inactive",
            is_active=False,
        )

        response = self.client.post(
            self.url, {"email": "inactive@example.com"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_invalid_email(self):
        """An invalid email address returns 400."""
        response = self.client.post(
            self.url, {"email": "not-an-email"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_reset_missing_email(self):
        """A missing email address returns 400."""
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class PasswordConfirmViewTests(TestCase):
    """Tests for the password confirm endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.user = create_user()
        self.token = password_reset_token.make_token(self.user)
        self.url = reverse(
            "password_confirm", args=[encode_uid(self.user), self.token]
        )
        self.payload = {
            "new_password": NEW_PASSWORD,
            "confirm_password": NEW_PASSWORD,
        }

    def test_confirm_success(self):
        """A valid link changes the password."""
        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertFalse(self.user.check_password(VALID_PASSWORD))

    def test_login_with_new_password(self):
        """The user can log in with the new password."""
        self.client.post(self.url, self.payload, format="json")

        response = self.client.post(
            reverse("login"),
            {"email": "user@example.com", "password": NEW_PASSWORD},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_confirm_token_only_works_once(self):
        """A reset link cannot be used twice."""
        self.client.post(self.url, self.payload, format="json")

        response = self.client.post(
            self.url,
            {
                "new_password": "An0ther!Passw0rd",
                "confirm_password": "An0ther!Passw0rd",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))

    def test_confirm_password_mismatch(self):
        """Passwords that do not match keep the old password."""
        self.payload["confirm_password"] = "Other!Passw0rd"

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(VALID_PASSWORD))

    def test_confirm_invalid_token(self):
        """An invalid reset token returns 400."""
        url = reverse(
            "password_confirm", args=[encode_uid(self.user), "invalid-token"]
        )

        response = self.client.post(url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_confirm_invalid_uid(self):
        """An invalid uid returns 400."""
        url = reverse("password_confirm", args=["invalid", self.token])

        response = self.client.post(url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_confirm_inactive_user(self):
        """An inactive user cannot reset the password."""
        inactive = create_user(
            email="inactive@example.com",
            username="inactive",
            is_active=False,
        )
        token = password_reset_token.make_token(inactive)
        url = reverse("password_confirm", args=[encode_uid(inactive), token])

        response = self.client.post(url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_activation_token_not_valid_for_reset(self):
        """An activation token cannot be used to reset a password."""
        token = account_activation_token.make_token(self.user)
        url = reverse("password_confirm", args=[encode_uid(self.user), token])

        response = self.client.post(url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class CookieJWTAuthenticationTests(TestCase):
    """Tests for the JWT authentication via cookie."""

    def setUp(self):
        self.factory = APIRequestFactory()
        self.auth = CookieJWTAuthentication()
        self.user = create_user()

    def test_authenticate_with_valid_cookie(self):
        """A valid cookie returns the user and the token."""
        request = self.factory.get("/")
        request.COOKIES["access_token"] = str(
            AccessToken.for_user(self.user)
        )

        user, token = self.auth.authenticate(request)

        self.assertEqual(user, self.user)
        self.assertEqual(int(token["user_id"]), self.user.id)

    def test_authenticate_without_cookie(self):
        """A missing cookie returns None."""
        request = self.factory.get("/")

        self.assertIsNone(self.auth.authenticate(request))

    def test_authenticate_with_invalid_cookie(self):
        """An invalid cookie raises InvalidToken."""
        request = self.factory.get("/")
        request.COOKIES["access_token"] = "invalid-token"

        with self.assertRaises(InvalidToken):
            self.auth.authenticate(request)


class EmailTaskTests(TestCase):
    """Tests for the email jobs of the RQ mail queue."""

    @patch("auth_app.api.tasks.django_rq.get_queue")
    def test_enqueue_uses_mail_queue_after_commit(self, mock_get_queue):
        """The job is queued in the mail queue after the commit."""
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            enqueue_email_job(send_activation_email_job, 42)

        mock_get_queue.assert_not_called()
        callbacks[0]()

        mock_get_queue.assert_called_once_with(MAIL_QUEUE)
        self.assertEqual(MAIL_QUEUE, "default")
        enqueue = mock_get_queue.return_value.enqueue
        args, kwargs = enqueue.call_args
        self.assertEqual(args, (send_activation_email_job, 42))
        self.assertEqual(kwargs["retry"].max, 3)
        self.assertEqual(kwargs["retry"].intervals, MAIL_RETRY_INTERVALS)

    def test_activation_job_sends_email(self):
        """The activation job sends the email to an inactive user."""
        user = create_user(is_active=False)

        send_activation_email_job(user.pk)

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [user.email])

    def test_activation_job_skips_active_or_unknown_user(self):
        """No activation email for active or deleted users."""
        user = create_user(is_active=True)

        send_activation_email_job(user.pk)
        send_activation_email_job(999999)

        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset_job_sends_email(self):
        """The password reset job sends the email to an active user."""
        user = create_user(is_active=True)

        send_password_reset_email_job(user.pk)

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [user.email])

    def test_password_reset_job_skips_inactive_or_unknown_user(self):
        """No password reset email for inactive or deleted users."""
        user = create_user(is_active=False)

        send_password_reset_email_job(user.pk)
        send_password_reset_email_job(999999)

        self.assertEqual(len(mail.outbox), 0)

    @patch("auth_app.api.tasks.send_activation_email")
    def test_job_raises_on_smtp_error(self, mock_send):
        """A failing send raises, so RQ can retry the job."""
        mock_send.side_effect = OSError("SMTP down")
        user = create_user(is_active=False)

        with self.assertRaises(OSError):
            send_activation_email_job(user.pk)
