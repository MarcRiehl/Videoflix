import django_rq
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .api.tasks import convert_video
from .api.utils import clear_video_list_cache, delete_hls_files
from .models import Video


@receiver(post_save, sender=Video)
@receiver(post_delete, sender=Video)
def invalidate_video_list_cache(sender, instance, **kwargs):
    """Clear the cached video list after any change to a video."""
    # After commit, so no request can cache the old state again
    transaction.on_commit(clear_video_list_cache)


@receiver(pre_save, sender=Video)
def remember_previous_video_file(sender, instance, **kwargs):
    """Store the previous video file to detect a replaced upload."""
    instance._previous_video_file = None
    if instance.pk:
        instance._previous_video_file = (
            Video.objects.filter(pk=instance.pk)
            .values_list("video_file", flat=True)
            .first()
        )


@receiver(post_save, sender=Video)
def enqueue_video_conversion(sender, instance, created, **kwargs):
    """Queue the conversion for new videos and replaced video files."""
    previous_file = getattr(instance, "_previous_video_file", None)
    file_changed = previous_file != instance.video_file.name

    if not created and not file_changed:
        return

    if not created:
        Video.objects.filter(pk=instance.pk).update(is_converted=False)
        if previous_file:
            instance.video_file.storage.delete(previous_file)

    # Enqueue after commit so the worker can read the saved video
    video_id = instance.pk
    transaction.on_commit(
        lambda: django_rq.enqueue(convert_video, video_id)
    )


@receiver(post_delete, sender=Video)
def delete_video_files(sender, instance, **kwargs):
    """Delete the original, the thumbnail and all HLS files of a video."""
    if instance.video_file:
        instance.video_file.delete(save=False)
    if instance.thumbnail_url:
        instance.thumbnail_url.delete(save=False)
    delete_hls_files(instance.pk)
