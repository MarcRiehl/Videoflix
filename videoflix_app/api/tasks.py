from videoflix_app.models import Video
from .utils import (
    RESOLUTIONS,
    convert_to_hls,
    create_thumbnail,
    delete_hls_files,
    get_hls_dir,
)


def convert_video(video_id):
    """RQ job: create HLS renditions and a thumbnail for a video."""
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
