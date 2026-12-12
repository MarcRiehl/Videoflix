from django.apps import AppConfig


class VideoflixAppConfig(AppConfig):
    name = 'videoflix_app'

    def ready(self):
        from . import signals
