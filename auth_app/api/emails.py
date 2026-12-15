from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes
from django.utils.http import urlencode, urlsafe_base64_encode

from .utils import account_activation_token, password_reset_token

ACTIVATION_PAGE = "pages/auth/activate.html"
PASSWORD_CONFIRM_PAGE = "pages/auth/confirm_password.html"

ACTIVATION_TEMPLATE = "emails/activation"
PASSWORD_RESET_TEMPLATE = "emails/password-reset"


def build_frontend_url(page, uid, token):
    """Build a frontend link like <page>?uid=<uid>&token=<token>.

    Args:
        page (str): Path of the frontend page, relative to FRONTEND_URL.
        uid (str): Base64 encoded primary key of the user.
        token (str): The activation or password reset token.

    Returns:
        str: The absolute URL of the frontend page.
    """
    query = urlencode({"uid": uid, "token": token})
    return f"{settings.FRONTEND_URL}/{page}?{query}"


def send_template_email(subject, template, context, recipient):
    """Render a .txt and an .html template and send them as one email.

    Args:
        subject (str): Subject of the email.
        template (str): Template path without file extension.
        context (dict): Variables for both templates.
        recipient (str): Email address of the recipient.

    Returns:
        None

    Raises:
        smtplib.SMTPException: If the mail server rejects the email.
        OSError: If the connection to the mail server fails.
    """
    send_mail(
        subject=subject,
        message=render_to_string(f"{template}.txt", context),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient],
        html_message=render_to_string(f"{template}.html", context),
        fail_silently=False,
    )


def send_activation_email(user):
    """Send the account activation email as plain text and HTML.

    Args:
        user (User): The user who receives the activation link.

    Returns:
        tuple[str, str]: The Base64 encoded primary key of the user and
            the activation token.

    Raises:
        smtplib.SMTPException: If the mail server rejects the email.
        OSError: If the connection to the mail server fails.
    """
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = account_activation_token.make_token(user)

    context = {
        "username": user.username,
        "activation_url": build_frontend_url(ACTIVATION_PAGE, uid, token),
        "logo_url": settings.LOGO_URL,
    }
    send_template_email(
        "Activate your Videoflix account",
        ACTIVATION_TEMPLATE,
        context,
        user.email,
    )

    return uid, token


def send_password_reset_email(user):
    """Send the password reset email as plain text and HTML.

    Args:
        user (User): The user who receives the password reset link.

    Returns:
        None

    Raises:
        smtplib.SMTPException: If the mail server rejects the email.
        OSError: If the connection to the mail server fails.
    """
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = password_reset_token.make_token(user)

    context = {
        "username": user.username,
        "reset_url":build_frontend_url(PASSWORD_CONFIRM_PAGE, uid, token),
        "logo_url": settings.LOGO_URL,
    }
    send_template_email(
        "Reset your Videoflix password",
        PASSWORD_RESET_TEMPLATE,
        context,
        user.email,
    )
