from django.apps import AppConfig


class VideoflixAppConfig(AppConfig):
    name = 'videoflix_app'

    def ready(self):
        # Register the signal handlers (conversion queue, file cleanup)
        from . import signals  # noqa: F401
