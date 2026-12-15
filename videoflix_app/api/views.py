from django.conf import settings
from django.core.cache import cache
from django.http import FileResponse, Http404
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from videoflix_app.models import Video
from .serializers import VideoSerializer
from .utils import (
    MANIFEST_NAME,
    SEGMENT_PATTERN,
    get_hls_file_path,
    get_video_list_cache_key,
)


class VideoListView(ListAPIView):
    """Returns a cached list of all converted videos, ordered by newest first."""
    queryset = Video.objects.filter(is_converted=True).order_by(
        "-created_at", "-id"
    )
    serializer_class = VideoSerializer
    permission_classes = [IsAuthenticated]

    def list(self, request, *args, **kwargs):
        """Return all converted videos, newest first.

        The serialized list is cached per host, because the thumbnail URLs
        are absolute. The database is only queried if no cached list exists.

        Args:
            request (Request): The authenticated GET request. Its host
                determines the cache key.
            *args: Additional positional arguments (unused).
            **kwargs: Additional keyword arguments (unused).

        Returns:
            Response: The list of serialized videos.
        """
        cache_key = get_video_list_cache_key(request)
        data = cache.get(cache_key)

        if data is None:
            serializer = self.get_serializer(self.get_queryset(), many=True)
            data = list(serializer.data)
            cache.set(cache_key, data, settings.CACHE_TTL)

        return Response(data)


class HlsFileView(APIView):
    """Base view that streams one HLS file of a converted video."""

    permission_classes = [IsAuthenticated]
    content_type = None

    def get_hls_response(self, movie_id, resolution, filename):
        """Stream one HLS file of a converted video.

        Args:
            movie_id (int): Primary key of the video.
            resolution (str): Name of the HLS resolution, e.g. "720p".
            filename (str): Name of the manifest or segment file.

        Returns:
            FileResponse: The file, sent with the content type of the view.

        Raises:
            Http404: If the video or the file does not exist, or if the
                video is not converted yet.
        """
        if not Video.objects.filter(pk=movie_id, is_converted=True).exists():
            raise Http404("Video not found.")

        path = get_hls_file_path(movie_id, resolution, filename)
        return FileResponse(open(path, "rb"), content_type=self.content_type)


class VideoManifestView(HlsFileView):
    """GET /api/video/<movie_id>/<resolution>/index.m3u8"""

    content_type = "application/vnd.apple.mpegurl"

    def get(self, request, movie_id, resolution):
        """Return the HLS manifest of a video in the given resolution.

        Args:
            request (Request): The authenticated GET request.
            movie_id (int): Primary key of the video.
            resolution (str): Name of the HLS resolution, e.g. "720p".

        Returns:
            FileResponse: The HLS manifest file.

        Raises:
            Http404: If the video or the manifest does not exist, or if the
                video is not converted yet.
        """
        return self.get_hls_response(movie_id, resolution, MANIFEST_NAME)


class VideoSegmentView(HlsFileView):
    """GET /api/video/<movie_id>/<resolution>/<segment>/"""

    content_type = "video/MP2T"

    def get(self, request, movie_id, resolution, segment):
        """Return one HLS segment of a video in the given resolution.

        Args:
            request (Request): The authenticated GET request.
            movie_id (int): Primary key of the video.
            resolution (str): Name of the HLS resolution, e.g. "720p".
            segment (str): File name of the HLS segment.

        Returns:
            FileResponse: The HLS segment file.

        Raises:
            Http404: If the segment name is invalid, if the video or the
                segment does not exist, or if the video is not converted yet.
        """
        if not SEGMENT_PATTERN.match(segment):
            raise Http404("Segment not found.")
        return self.get_hls_response(movie_id, resolution, segment)
