from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User
from .api.forms import UsernameAdminAuthenticationForm


admin.site.login_form = UsernameAdminAuthenticationForm


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    """Admin view of the users, sorted and searchable by username."""

    ordering = ("username",)

    list_display = (
        "username",
        "email",
        "is_active",
        "is_staff",
    )

    search_fields = ("username", "email")
