import os
import re
import shutil
import subprocess

from django.conf import settings
from django.core.cache import cache
from django.http import Http404


# Target heights of the HLS renditions, keyed by the resolution name used
# in the URLs (/api/video/<id>/<resolution>/index.m3u8)
RESOLUTIONS = {
    "480p": 480,
    "720p": 720,
    "1080p": 1080,
}

HLS_ROOT = "hls"
MANIFEST_NAME = "index.m3u8"
SEGMENT_DURATION = 10
# Segment names as written by ffmpeg (-hls_segment_filename %03d.ts)
SEGMENT_PATTERN = re.compile(r"^\d+\.ts$")
THUMBNAIL_DIR = "thumbnails"
THUMBNAIL_SECOND = 1
VIDEO_LIST_CACHE_PREFIX = "video_list"


def get_video_list_cache_key(request):
    """Cache key per host, because thumbnail URLs are absolute."""
    return f"{VIDEO_LIST_CACHE_PREFIX}:{request.get_host()}"


def clear_video_list_cache():
    """Remove all cached video lists (django-redis pattern delete)."""
    cache.delete_pattern(f"{VIDEO_LIST_CACHE_PREFIX}:*")


def get_hls_dir(video_id, resolution=None):
    """Return the absolute HLS directory of a video or one resolution."""
    path = os.path.join(settings.MEDIA_ROOT, HLS_ROOT, str(video_id))
    if resolution:
        path = os.path.join(path, resolution)
    return path


def run_ffmpeg(arguments):
    """Run ffmpeg with the given arguments and raise on failure."""
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    subprocess.run(command + arguments, check=True, capture_output=True)


def convert_to_hls(source_path, output_dir, height):
    """Convert a video into one HLS rendition (index.m3u8 + .ts files)."""
    os.makedirs(output_dir, exist_ok=True)
    run_ffmpeg([
        "-i", source_path,
        "-vf", f"scale=-2:{height}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-force_key_frames", f"expr:gte(t,n_forced*{SEGMENT_DURATION})",
        "-c:a", "aac",
        "-b:a", "128k",
        "-ac", "2",
        "-f", "hls",
        "-hls_time", str(SEGMENT_DURATION),
        "-hls_playlist_type", "vod",
        "-hls_segment_filename", os.path.join(output_dir, "%03d.ts"),
        os.path.join(output_dir, MANIFEST_NAME),
    ])


def get_hls_file_path(video_id, resolution, filename):
    """Return the path of an existing HLS file or raise Http404.

    Only known resolutions, the manifest and ffmpeg segment names are
    accepted, so no path outside the HLS directory can be requested.
    """
    is_valid_name = (
        filename == MANIFEST_NAME or SEGMENT_PATTERN.match(filename)
    )
    if resolution not in RESOLUTIONS or not is_valid_name:
        raise Http404("File not found.")

    path = os.path.join(get_hls_dir(video_id, resolution), filename)
    if not os.path.isfile(path):
        raise Http404("File not found.")

    return path


def create_thumbnail(source_path, video_id):
    """Grab a frame of the video as JPEG; return the path below MEDIA_ROOT."""
    relative_path = f"{THUMBNAIL_DIR}/video_{video_id}.jpg"
    output_path = os.path.join(settings.MEDIA_ROOT, relative_path)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    # Videos shorter than THUMBNAIL_SECOND fall back to the first frame
    for second in (THUMBNAIL_SECOND, 0):
        run_ffmpeg([
            "-ss", str(second),
            "-i", source_path,
            "-frames:v", "1",
            "-vf", "scale=640:-2",
            output_path,
        ])
        if os.path.exists(output_path):
            return relative_path

    return None


def delete_hls_files(video_id):
    """Remove all HLS files of a video."""
    shutil.rmtree(get_hls_dir(video_id), ignore_errors=True)
