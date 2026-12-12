from django.contrib import admin
from .models import Video


@admin.register(Video)
class VideoAdmin(admin.ModelAdmin):
    """Admin configuration for uploading and managing videos.

    The creation date and the conversion status are read-only.
    """

    list_display = ("id", "title", "category", "is_converted", "created_at")
    list_filter = ("category", "is_converted")
    search_fields = ("title", "description")
    # is_converted is only set by the conversion task (convert_video)
    readonly_fields = ("created_at", "is_converted")
