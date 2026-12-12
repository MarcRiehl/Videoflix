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
    """Build the cache key of the video list for the requested host.

    The key differs per host, because the thumbnail URLs are absolute.

    Args:
        request (Request): The request whose host is used in the key.

    Returns:
        str: The cache key of the video list.
    """
    return f"{VIDEO_LIST_CACHE_PREFIX}:{request.get_host()}"


def clear_video_list_cache():
    """Remove the cached video lists of all hosts.

    Uses the pattern delete of django-redis.

    Returns:
        None
    """
    cache.delete_pattern(f"{VIDEO_LIST_CACHE_PREFIX}:*")


def get_hls_dir(video_id, resolution=None):
    """Return the HLS directory of a video or of one of its resolutions.

    Args:
        video_id (int): Primary key of the video.
        resolution (str | None): Name of the HLS resolution, e.g. "720p".
            If omitted, the directory of the whole video is returned.

    Returns:
        str: The directory path below MEDIA_ROOT.
    """
    path = os.path.join(settings.MEDIA_ROOT, HLS_ROOT, str(video_id))
    if resolution:
        path = os.path.join(path, resolution)
    return path


def run_ffmpeg(arguments):
    """Run ffmpeg with the given arguments.

    Existing output files are overwritten.

    Args:
        arguments (list[str]): Command line arguments passed to ffmpeg.

    Returns:
        None

    Raises:
        subprocess.CalledProcessError: If ffmpeg exits with an error.
        FileNotFoundError: If ffmpeg is not installed.
    """
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    subprocess.run(command + arguments, check=True, capture_output=True)


def convert_to_hls(source_path, output_dir, height):
    """Convert a video into one HLS rendition.

    Writes the manifest (index.m3u8) and the .ts segments to the output
    directory, which is created if it does not exist.

    Args:
        source_path (str): Path of the source video file.
        output_dir (str): Directory the HLS files are written to.
        height (int): Target height in pixels; the width is scaled to keep
            the aspect ratio.

    Returns:
        None

    Raises:
        subprocess.CalledProcessError: If the conversion fails.
    """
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
    """Return the path of an existing HLS file.

    Only known resolutions, the manifest and ffmpeg segment names are
    accepted, so no path outside the HLS directory can be requested.

    Args:
        video_id (int): Primary key of the video.
        resolution (str): Name of the HLS resolution, e.g. "720p".
        filename (str): Name of the manifest or segment file.

    Returns:
        str: The path of the HLS file.

    Raises:
        Http404: If the resolution or file name is invalid, or if the file
            does not exist.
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
    """Save one frame of a video as a JPEG thumbnail.

    Args:
        source_path (str): Path of the source video file.
        video_id (int): Primary key of the video, used in the file name.

    Returns:
        str | None: The thumbnail path relative to MEDIA_ROOT, or None if
            no frame could be extracted.

    Raises:
        subprocess.CalledProcessError: If ffmpeg exits with an error.
    """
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
    """Remove all HLS files of a video.

    Errors, such as a missing directory, are ignored.

    Args:
        video_id (int): Primary key of the video.

    Returns:
        None
    """
    shutil.rmtree(get_hls_dir(video_id), ignore_errors=True)
