from django.urls import path
from .views import (
    ActivationView,
    CookieTokenRefreshView,
    LoginView,
    LogoutView,
    PasswordConfirmView,
    PasswordResetView,
    RegistrationView,
)

urlpatterns = [
    path("login/", LoginView.as_view(), name="login"),
    path("register/", RegistrationView.as_view(), name="register"),
    path(
        "activate/<uidb64>/<token>/",
        ActivationView.as_view(),
        name="activate",
    ),
    path("logout/", LogoutView.as_view(), name="logout"),
    path(
        "token/refresh/",
        CookieTokenRefreshView.as_view(),
        name="token_refresh",
    ),
    path(
        "password_reset/",
        PasswordResetView.as_view(),
        name="password_reset",
    ),
    path(
        "password_confirm/<uidb64>/<token>/",
        PasswordConfirmView.as_view(),
        name="password_confirm",
    ),
]
