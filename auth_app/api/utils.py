
from django.contrib.auth.tokens import PasswordResetTokenGenerator


class AccountActivationTokenGenerator(PasswordResetTokenGenerator):

    def _make_hash_value(self, user, timestamp):
        return (
            str(user.pk)
            + user.password
            + str(user.is_active)
            + str(timestamp)
            + str(user.email)
        )


account_activation_token = AccountActivationTokenGenerator()

password_reset_token = PasswordResetTokenGenerator()
