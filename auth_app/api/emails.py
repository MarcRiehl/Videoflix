
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.mail.backends.console import (
    EmailBackend as ConsoleEmailBackend,
)
from django.utils.http import urlencode, urlsafe_base64_encode
from django.utils.encoding import force_bytes
from django.utils.html import escape
from .utils import (account_activation_token, password_reset_token)

# Frontend pages that read uid and token from the query string
ACTIVATION_PAGE = "pages/auth/activate.html"
PASSWORD_CONFIRM_PAGE = "pages/auth/confirm_password.html"


def build_frontend_url(page, uid, token):
    """Build a frontend link like <page>?uid=<uid>&token=<token>."""
    query = urlencode({"uid": uid, "token": token})
    return f"{settings.FRONTEND_URL}/{page}?{query}"


class ReadableConsoleEmailBackend(ConsoleEmailBackend):
    """Development backend that prints the plain text part undecoded.

    The default console backend prints the raw MIME message, where links
    are quoted-printable encoded (=3D, soft line breaks) and cannot be
    copied directly.
    """

    def write_message(self, message):
        separator = "-" * 79
        self.stream.write(
            f"{separator}\n"
            f"From: {message.from_email}\n"
            f"To: {', '.join(message.to)}\n"
            f"Subject: {message.subject}\n"
            f"{message.body}\n"
            f"{separator}\n"
        )

def send_activation_email(user):
    """Send HTML account activation email."""

    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = account_activation_token.make_token(user)

    activation_url = build_frontend_url(ACTIVATION_PAGE, uid, token)

    logo_url = settings.LOGO_URL

    subject = "Activate your Videoflix account"

    # Plain text version
    text_content = f"""
Hello {user.username},

Thank you for registering with Videoflix.
To complete your registration and verify your email address,
please click the following link:

{activation_url}

If you did not create an account with us,
please disregard this email.

Best regards,

Your Videoflix team!
"""

    # HTML version
    html_content = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Activate your Videoflix account</title>
    </head>

    <body style="
        margin: 0;
        padding: 20px 10px;
        background-color: #f4f4f4;
        font-family: Arial, Helvetica, sans-serif;
    ">

        <table
            role="presentation"
            width="100%"
            cellspacing="0"
            cellpadding="0"
            border="0"
        >
            <tr>
                <td align="center">

                    <!-- Mail container -->
                    <table
                        role="presentation"
                        width="100%"
                        cellspacing="0"
                        cellpadding="0"
                        border="0"
                        style="
                            max-width: 600px;
                            background-color: #ffffff;
                            border-radius: 8px;
                        "
                    >

                        <!-- Logo -->
                        <tr>
                            <td align="center" style="padding: 30px 20px;">
                                <img
                                    src="{logo_url}"
                                    alt="Videoflix Logo"
                                    width="360"
                                    style="
                                        display: block;
                                        width: 100%;
                                        max-width: 360px;
                                        height: auto;
                                        border: 0;
                                    "
                                >
                            </td>
                        </tr>

                        <!-- Email content -->
                        <tr>
                            <td style="
                                padding: 10px 30px 40px;
                                color: #333333;
                                font-size: 16px;
                                line-height: 1.6;
                                text-align: left;
                            ">

                                <p>Hello {escape(user.username)},</p>

                                <p>
                                    Thank you for registering with Videoflix.
                                    To complete your registration and verify
                                    your email address, please click the link below:
                                </p>

                                <!-- Activation button -->
                                <table
                                    role="presentation"
                                    cellspacing="0"
                                    cellpadding="0"
                                    border="0"
                                    style="margin: 25px 0;"
                                >
                                    <tr>
                                        <td
                                            align="left"
                                            bgcolor="#1223d9"
                                            style="border-radius: 24px;"
                                        >
                                            <a
                                                href="{escape(activation_url)}"
                                                target="_blank"
                                                style="
                                                    display: inline-block;
                                                    padding: 12px 24px;
                                                    color: #ffffff;
                                                    font-family: Arial, Helvetica, sans-serif;
                                                    font-size: 16px;
                                                    font-weight: bold;
                                                    text-decoration: none;
                                                    border-radius: 6px;
                                                "
                                            >
                                                Activate account
                                            </a>
                                        </td>
                                    </tr>
                                </table>

                                <p>
                                    If you did not create an account with us,
                                    please disregard this email.
                                </p>

                                <p>
                                    Best regards,<br><br>
                                    Your Videoflix team!
                                </p>

                            </td>
                        </tr>

                    </table>

                </td>
            </tr>
        </table>

    </body>
    </html>
    """

    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email]
    )

    email.attach_alternative(html_content, "text/html")
    email.send(fail_silently=False)

    return uid, token


def send_password_reset_email(user):
    """Send password reset email."""

    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = password_reset_token.make_token(user)
    logo_url = settings.LOGO_URL

    reset_url = build_frontend_url(PASSWORD_CONFIRM_PAGE, uid, token)

    subject = "Reset your Videoflix password"

    text_content = f"""
Hello,

We received a request to reset your Videoflix password.

Please click the following link to set a new password:

{reset_url}

If you did not request a password reset, please disregard this email.

Best regards,

Your Videoflix team!
"""

    html_content = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
    </head>

    <body style="
        margin: 0;
        padding: 20px 10px;
        background-color: #f4f4f4;
        font-family: Arial, Helvetica, sans-serif;
    ">
        <table role="presentation" width="100%" cellspacing="0"
               cellpadding="0" border="0">
            <tr>
                <td align="center">
                    <table role="presentation" width="100%"
                           cellspacing="0" cellpadding="0" border="0"
                           style="max-width: 600px; background: #ffffff;
                                  border-radius: 8px;">
                        <tr>
                            <td style="padding: 10px 30px 40px;
                                       color:#333333; font-size:16px;
                                       line-height:1.6; text-align:left;">

                                <p>Hello,</p>

                                <p>
                                    we recently received a request to reset your password. 
                                    If you made this request, 
                                    please click on the following link to reset your password:
                                </p>

                                <table role="presentation" cellspacing="0"
                                       cellpadding="0" border="0"
                                       style="margin:25px 0;">
                                    <tr>
                                        <td bgcolor="#1223d9"
                                            style="border-radius:24px;">
                                            <a href="{escape(reset_url)}"
                                               target="_blank"
                                               style="display:inline-block;
                                                      padding:12px 24px;
                                                      color:#ffffff;
                                                      font-family:Arial, sans-serif;
                                                      font-size:16px;
                                                      font-weight:bold;
                                                      text-decoration:none;
                                                      border-radius:24px;">
                                                Reset password
                                            </a>
                                        </td>
                                    </tr>
                                </table>
								<p>
                                   Please note that for security reasons, 
                                   this link is only valid for 20 hours.
                                </p>
                                <p>
                                    If you did not request a password reset, 
                                    please ignore this email.
                                </p>

                                <p>
                                    Best regards,<br><br>
                                    Your Videoflix team!
                                </p>

                            </td>
                        </tr>
                        <tr>
                            <td align="left" style="padding: 0px 20px 30px 20px;">
                                <img src="{logo_url}"
                                     alt="Videoflix Logo"
                                     width="300"
                                     style="display:block; width:100%;
                                            max-width:300px; height:auto;">
                            </td>
                        </tr>
                    </table>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """

    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email]
    )

    email.attach_alternative(html_content, "text/html")
    email.send(fail_silently=False)
