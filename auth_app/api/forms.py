from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import authenticate


class UsernameAdminAuthenticationForm(AdminAuthenticationForm):
    """Admin login form that asks for the username instead of the email."""

    username = forms.CharField(
        label="Username",
        widget=forms.TextInput(attrs={"autofocus": True})
    )

    def clean(self):
        """Authenticate the user with the entered username and password.

        Returns:
            dict: The cleaned form data.

        Raises:
            ValidationError: If the username or password is wrong, or if the
                user is inactive or not a staff member.
        """
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")

        if username and password:
            self.user_cache = authenticate(
                self.request,
                username=username,
                password=password
            )

            if self.user_cache is None:
                raise self.get_invalid_login_error()

            self.confirm_login_allowed(self.user_cache)

        return self.cleaned_data
