import django_rq
from django.contrib.auth import get_user_model
from django.db import transaction
from rq import Retry

from .emails import send_activation_email, send_password_reset_email

User = get_user_model()

MAIL_QUEUE = "default"
MAIL_RETRY_INTERVALS = [10, 30, 60]


def send_activation_email_job(user_id):
    """Send the activation email to a user who is not active yet.

    Args:
        user_id (int): Primary key of the user.

    Returns:
        None

    Raises:
        smtplib.SMTPException: If the mail server rejects the email.
        OSError: If the connection to the mail server fails.
    """
    user = User.objects.filter(pk=user_id, is_active=False).first()
    if user is None:
        return

    send_activation_email(user)


def send_password_reset_email_job(user_id):
    """Send the password reset email to an active user.

    Args:
        user_id (int): Primary key of the user.

    Returns:
        None

    Raises:
        smtplib.SMTPException: If the mail server rejects the email.
        OSError: If the connection to the mail server fails.
    """
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return

    send_password_reset_email(user)


def enqueue_email_job(job, user_id):
    """Queue an email job after the current transaction is committed.

    The job runs in the mail queue and is retried if sending fails.

    Args:
        job (Callable[[int], None]): The email job to run.
        user_id (int): Primary key of the user who receives the email.

    Returns:
        None
    """
    retry = Retry(
        max=len(MAIL_RETRY_INTERVALS), interval=MAIL_RETRY_INTERVALS
    )
    transaction.on_commit(
        lambda: django_rq.get_queue(MAIL_QUEUE).enqueue(
            job, user_id, retry=retry
        )
    )
