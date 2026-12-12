
from django.contrib.auth.tokens import PasswordResetTokenGenerator


class AccountActivationTokenGenerator(PasswordResetTokenGenerator):
    """Token generator for the account activation links.

    A token becomes invalid as soon as the account is activated, because
    the active state of the user is part of the hash.
    """

    def _make_hash_value(self, user, timestamp):
        """Build the user-specific value that is hashed into the token.

        If one of the user fields used here changes, all tokens created
        before become invalid.

        Args:
            user (User): The user the token is created for.
            timestamp (int): Creation time of the token in seconds.

        Returns:
            str: The primary key, password hash, active state, timestamp
                and email of the user as one string.
        """
        return (
            str(user.pk)
            + user.password
            + str(user.is_active)
            + str(timestamp)
            + str(user.email)
        )


account_activation_token = AccountActivationTokenGenerator()

password_reset_token = PasswordResetTokenGenerator()
