from videoflix_app.models import Video
from .utils import (
    RESOLUTIONS,
    clear_video_list_cache,
    convert_to_hls,
    create_thumbnail,
    delete_hls_files,
    get_hls_dir,
)


def convert_video(video_id):
    """Create the HLS renditions and the thumbnail of a video (RQ job).

    Existing HLS files are replaced, an existing thumbnail is kept. The
    video is then marked as converted and the cached video lists are
    cleared. Nothing happens if the video does not exist or has no file.

    Args:
        video_id (int): Primary key of the video.

    Returns:
        None

    Raises:
        subprocess.CalledProcessError: If ffmpeg exits with an error. The
            video is not marked as converted in this case.
    """
    video = Video.objects.filter(pk=video_id).first()
    if video is None or not video.video_file:
        return

    source_path = video.video_file.path

    # Start from a clean directory, e.g. after the video file was replaced
    delete_hls_files(video_id)
    for resolution, height in RESOLUTIONS.items():
        convert_to_hls(source_path, get_hls_dir(video_id, resolution), height)

    fields = {"is_converted": True}
    if not video.thumbnail_url:
        thumbnail_path = create_thumbnail(source_path, video_id)
        if thumbnail_path:
            fields["thumbnail_url"] = thumbnail_path

    # update() does not send post_save, so no new conversion is triggered
    Video.objects.filter(pk=video_id).update(**fields)
    # update() bypasses the signals, so the converted video has to be
    # made visible in the cached list here
    clear_video_list_cache()
