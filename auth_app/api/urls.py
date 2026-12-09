from django.urls import path
from .views import LoginView, RegistrationView, ActivationView

urlpatterns = [
    path("login/", LoginView.as_view(), name="login"),
    path("register/", RegistrationView.as_view(), name="register"),
    path("activate/<uidb64>/<token>/", ActivationView.as_view(), name="activate"),
]