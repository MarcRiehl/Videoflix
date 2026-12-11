import os
import shutil
import tempfile
from datetime import timedelta
from unittest.mock import call, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from videoflix_app.api import utils
from videoflix_app.api.tasks import convert_video
from videoflix_app.models import Video


User = get_user_model()
TEMP_MEDIA_ROOT = tempfile.mkdtemp()

# Separate key prefix, so tests never touch the real cached data
TEST_CACHES = {
    "default": {
        **settings.CACHES["default"],
        "KEY_PREFIX": "videoflix_test",
    }
}


def create_video(title="Test video", **kwargs):
    """Create a video with a small dummy upload."""
    upload = SimpleUploadedFile(
        "clip.mp4", b"fake video content", content_type="video/mp4"
    )
    return Video.objects.create(
        title=title,
        description="Description",
        video_file=upload,
        **kwargs,
    )


@override_settings(MEDIA_ROOT=TEMP_MEDIA_ROOT, CACHES=TEST_CACHES)
class MediaTestCase(TestCase):
    """Base class that keeps test files and cache out of the real data."""

    def _pre_setup(self):
        super()._pre_setup()
        # Only deletes keys with the test prefix
        cache.delete_pattern("*")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TEMP_MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()


@patch("videoflix_app.signals.django_rq.enqueue")
class VideoSignalTests(MediaTestCase):

    def test_new_video_enqueues_conversion(self, mock_enqueue):
        with self.captureOnCommitCallbacks(execute=True):
            video = create_video()

        mock_enqueue.assert_called_once_with(convert_video, video.pk)

    def test_enqueue_waits_for_commit(self, mock_enqueue):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            video = create_video()

        mock_enqueue.assert_not_called()
        for callback in callbacks:
            callback()
        mock_enqueue.assert_called_once_with(convert_video, video.pk)

    def test_new_video_is_not_converted(self, mock_enqueue):
        video = create_video()

        self.assertFalse(video.is_converted)

    def test_save_without_file_change_does_not_enqueue(self, mock_enqueue):
        video = create_video()
        mock_enqueue.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            video.title = "New title"
            video.save()

        mock_enqueue.assert_not_called()

    def test_replaced_file_enqueues_conversion_again(self, mock_enqueue):
        video = create_video(is_converted=True)
        old_path = video.video_file.path
        mock_enqueue.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            video.video_file = SimpleUploadedFile("new.mp4", b"new content")
            video.save()

        mock_enqueue.assert_called_once_with(convert_video, video.pk)
        video.refresh_from_db()
        self.assertFalse(video.is_converted)
        self.assertFalse(os.path.exists(old_path))

    def test_delete_removes_files(self, mock_enqueue):
        video = create_video(
            thumbnail_url=SimpleUploadedFile("thumb.jpg", b"image")
        )
        video_path = video.video_file.path
        thumbnail_path = video.thumbnail_url.path
        hls_dir = utils.get_hls_dir(video.pk, "480p")
        os.makedirs(hls_dir)

        video.delete()

        self.assertFalse(os.path.exists(video_path))
        self.assertFalse(os.path.exists(thumbnail_path))
        self.assertFalse(os.path.exists(utils.get_hls_dir(video.pk)))


@patch("videoflix_app.signals.django_rq.enqueue")
@patch("videoflix_app.api.tasks.create_thumbnail")
@patch("videoflix_app.api.tasks.convert_to_hls")
class ConvertVideoTaskTests(MediaTestCase):

    def test_converts_all_resolutions(self, mock_hls, mock_thumb, _):
        mock_thumb.return_value = "thumbnails/video_1.jpg"
        video = create_video()

        convert_video(video.pk)

        expected = [
            call(
                video.video_file.path,
                utils.get_hls_dir(video.pk, resolution),
                height,
            )
            for resolution, height in utils.RESOLUTIONS.items()
        ]
        self.assertEqual(mock_hls.call_args_list, expected)

    def test_marks_video_as_converted(self, mock_hls, mock_thumb, _):
        mock_thumb.return_value = None
        video = create_video()

        convert_video(video.pk)

        video.refresh_from_db()
        self.assertTrue(video.is_converted)

    def test_creates_thumbnail_if_missing(self, mock_hls, mock_thumb, _):
        mock_thumb.return_value = "thumbnails/video_1.jpg"
        video = create_video()

        convert_video(video.pk)

        mock_thumb.assert_called_once_with(video.video_file.path, video.pk)
        video.refresh_from_db()
        self.assertEqual(video.thumbnail_url.name, "thumbnails/video_1.jpg")

    def test_keeps_uploaded_thumbnail(self, mock_hls, mock_thumb, _):
        video = create_video(
            thumbnail_url=SimpleUploadedFile("own.jpg", b"image")
        )
        thumbnail_name = video.thumbnail_url.name

        convert_video(video.pk)

        mock_thumb.assert_not_called()
        video.refresh_from_db()
        self.assertEqual(video.thumbnail_url.name, thumbnail_name)

    def test_does_not_enqueue_again(self, mock_hls, mock_thumb, mock_enqueue):
        mock_thumb.return_value = "thumbnails/video_1.jpg"
        video = create_video()
        mock_enqueue.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            convert_video(video.pk)

        mock_enqueue.assert_not_called()

    def test_unknown_video_is_ignored(self, mock_hls, mock_thumb, _):
        convert_video(999999)

        mock_hls.assert_not_called()
        mock_thumb.assert_not_called()

    def test_failed_conversion_keeps_video_unconverted(
            self, mock_hls, mock_thumb, _):
        mock_hls.side_effect = Exception("ffmpeg failed")
        video = create_video()

        with self.assertRaises(Exception):
            convert_video(video.pk)

        video.refresh_from_db()
        self.assertFalse(video.is_converted)


@patch("videoflix_app.api.utils.subprocess.run")
class FfmpegUtilsTests(MediaTestCase):

    def test_convert_to_hls_command(self, mock_run):
        output_dir = utils.get_hls_dir(1, "720p")

        utils.convert_to_hls("/tmp/source.mp4", output_dir, 720)

        command = mock_run.call_args.args[0]
        self.assertEqual(command[0], "ffmpeg")
        self.assertIn("scale=-2:720", command)
        self.assertIn("libx264", command)
        self.assertIn("aac", command)
        self.assertIn("hls", command)
        self.assertEqual(command[-1], os.path.join(output_dir, "index.m3u8"))
        self.assertTrue(os.path.isdir(output_dir))
        self.assertTrue(mock_run.call_args.kwargs["check"])

    def test_hls_dir_layout(self, mock_run):
        self.assertEqual(
            utils.get_hls_dir(5, "1080p"),
            os.path.join(TEMP_MEDIA_ROOT, "hls", "5", "1080p"),
        )

    def test_create_thumbnail_returns_relative_path(self, mock_run):
        def write_frame(command, **kwargs):
            with open(command[-1], "wb") as image:
                image.write(b"jpeg")

        mock_run.side_effect = write_frame

        result = utils.create_thumbnail("/tmp/source.mp4", 7)

        self.assertEqual(result, "thumbnails/video_7.jpg")
        self.assertEqual(mock_run.call_count, 1)

    def test_create_thumbnail_falls_back_to_first_frame(self, mock_run):
        result = utils.create_thumbnail("/tmp/source.mp4", 8)

        self.assertIsNone(result)
        self.assertEqual(mock_run.call_count, 2)
        seconds = [c.args[0][c.args[0].index("-ss") + 1]
                   for c in mock_run.call_args_list]
        self.assertEqual(seconds, ["1", "0"])


@patch("videoflix_app.signals.django_rq.enqueue")
class HlsViewTests(MediaTestCase):

    MANIFEST = b"#EXTM3U\n#EXTINF:10.0,\n000.ts\n#EXT-X-ENDLIST\n"
    SEGMENT = b"\x47segment-bytes"

    def setUp(self):
        with patch("videoflix_app.signals.django_rq.enqueue"):
            self.video = create_video(is_converted=True)
        self.write_hls_file("720p", "index.m3u8", self.MANIFEST)
        self.write_hls_file("720p", "000.ts", self.SEGMENT)

        self.client = APIClient()
        user = User.objects.create_user(
            username="viewer",
            email="viewer@example.com",
            password="Str0ng!Passw0rd",
        )
        self.client.cookies["access_token"] = str(
            AccessToken.for_user(user)
        )

    def tearDown(self):
        utils.delete_hls_files(self.video.pk)

    def write_hls_file(self, resolution, filename, content):
        directory = utils.get_hls_dir(self.video.pk, resolution)
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, filename), "wb") as hls_file:
            hls_file.write(content)

    def manifest_url(self, resolution="720p", movie_id=None):
        return reverse(
            "video-manifest", args=[movie_id or self.video.pk, resolution]
        )

    def segment_url(self, segment="000.ts", resolution="720p"):
        return reverse(
            "video-segment", args=[self.video.pk, resolution, segment]
        )

    def get_content(self, response):
        return b"".join(response.streaming_content)

    def test_manifest_success(self, _):
        response = self.client.get(self.manifest_url())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response["Content-Type"], "application/vnd.apple.mpegurl"
        )
        self.assertEqual(self.get_content(response), self.MANIFEST)

    def test_manifest_requires_authentication(self, _):
        response = APIClient().get(self.manifest_url())

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_manifest_unknown_video(self, _):
        response = self.client.get(self.manifest_url(movie_id=999999))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_manifest_unconverted_video(self, _):
        Video.objects.filter(pk=self.video.pk).update(is_converted=False)

        response = self.client.get(self.manifest_url())

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_manifest_invalid_resolution(self, _):
        response = self.client.get(self.manifest_url(resolution="4k"))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_manifest_missing_file(self, _):
        response = self.client.get(self.manifest_url(resolution="480p"))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_segment_success(self, _):
        response = self.client.get(self.segment_url())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Content-Type"], "video/MP2T")
        self.assertEqual(self.get_content(response), self.SEGMENT)

    def test_segment_without_trailing_slash(self, _):
        url = f"/api/video/{self.video.pk}/720p/000.ts"

        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Content-Type"], "video/MP2T")

    def test_segment_requires_authentication(self, _):
        response = APIClient().get(self.segment_url())

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_segment_missing_file(self, _):
        response = self.client.get(self.segment_url(segment="999.ts"))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_segment_invalid_name(self, _):
        for segment in ("index.m3u8", "000.mp4", "abc.ts", ".ts"):
            with self.subTest(segment=segment):
                response = self.client.get(self.segment_url(segment=segment))

                self.assertEqual(
                    response.status_code, status.HTTP_404_NOT_FOUND
                )

    def test_segment_path_traversal(self, _):
        urls = [
            f"/api/video/{self.video.pk}/720p/..%2F..%2Fsecret.ts/",
            f"/api/video/{self.video.pk}/..%2F720p/000.ts/",
            f"/api/video/{self.video.pk}/720p/%2E%2E/",
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)

                self.assertEqual(
                    response.status_code, status.HTTP_404_NOT_FOUND
                )

    def test_get_hls_file_path_rejects_traversal(self, _):
        for resolution, filename in [
            ("720p", "../720p/000.ts"),
            ("../720p", "000.ts"),
            ("720p", "/etc/passwd"),
        ]:
            with self.subTest(resolution=resolution, filename=filename):
                with self.assertRaises(Http404):
                    utils.get_hls_file_path(
                        self.video.pk, resolution, filename
                    )


@patch("videoflix_app.signals.django_rq.enqueue")
class VideoListViewTests(MediaTestCase):

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("list-videos")
        self.user = User.objects.create_user(
            username="viewer",
            email="viewer@example.com",
            password="Str0ng!Passw0rd",
        )
        self.client.cookies["access_token"] = str(
            AccessToken.for_user(self.user)
        )

    def test_requires_authentication(self, _):
        response = APIClient().get(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_lists_only_converted_videos(self, _):
        converted = create_video(title="Ready", is_converted=True)
        create_video(title="Processing")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([v["id"] for v in response.data], [converted.pk])

    def test_ordered_by_created_at_desc(self, _):
        old = create_video(title="Old", is_converted=True)
        middle = create_video(title="Middle", is_converted=True)
        new = create_video(title="New", is_converted=True)
        now = timezone.now()
        for video, days in ((old, 3), (middle, 2), (new, 1)):
            Video.objects.filter(pk=video.pk).update(
                created_at=now - timedelta(days=days)
            )

        response = self.client.get(self.url)

        self.assertEqual(
            [v["title"] for v in response.data], ["New", "Middle", "Old"]
        )

    def test_order_within_category_is_newest_first(self, _):
        now = timezone.now()
        for title, category, days in (
            ("Drama old", "Drama", 5),
            ("Action new", "Action", 1),
            ("Drama new", "Drama", 2),
            ("Action old", "Action", 4),
        ):
            video = create_video(
                title=title, category=category, is_converted=True
            )
            Video.objects.filter(pk=video.pk).update(
                created_at=now - timedelta(days=days)
            )

        response = self.client.get(self.url)

        dramas = [v["title"] for v in response.data
                  if v["category"] == "Drama"]
        actions = [v["title"] for v in response.data
                   if v["category"] == "Action"]
        self.assertEqual(dramas, ["Drama new", "Drama old"])
        self.assertEqual(actions, ["Action new", "Action old"])

    def test_response_fields(self, _):
        create_video(is_converted=True)

        response = self.client.get(self.url)

        self.assertEqual(
            set(response.data[0].keys()),
            {
                "id",
                "created_at",
                "title",
                "description",
                "thumbnail_url",
                "category",
            },
        )


@patch("videoflix_app.signals.django_rq.enqueue")
class VideoAdminTests(MediaTestCase):

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="Str0ng!Passw0rd",
        )
        self.client.force_login(self.admin_user)

    def test_is_converted_is_read_only(self, _):
        video = create_video()
        url = reverse("admin:videoflix_app_video_change", args=[video.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        form_fields = response.context["adminform"].form.fields
        self.assertNotIn("is_converted", form_fields)

    def test_post_cannot_set_is_converted(self, _):
        video = create_video()
        url = reverse("admin:videoflix_app_video_change", args=[video.pk])

        response = self.client.post(url, {
            "title": video.title,
            "description": video.description,
            "category": video.category,
            "is_converted": "on",
        })

        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        video.refresh_from_db()
        self.assertFalse(video.is_converted)


@patch("videoflix_app.signals.django_rq.enqueue")
class VideoListCacheTests(MediaTestCase):

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("list-videos")
        user = User.objects.create_user(
            username="viewer",
            email="viewer@example.com",
            password="Str0ng!Passw0rd",
        )
        self.client.cookies["access_token"] = str(
            AccessToken.for_user(user)
        )

    def get_titles(self, **extra):
        response = self.client.get(self.url, **extra)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [video["title"] for video in response.data]

    def test_response_is_cached(self, _):
        create_video(title="First", is_converted=True)
        self.get_titles()

        cached = cache.get("video_list:testserver")

        self.assertEqual([video["title"] for video in cached], ["First"])

    def test_cached_response_served_without_db_change(self, _):
        create_video(title="First", is_converted=True)
        self.get_titles()

        # Without commit the invalidation does not run, the cache answers
        Video.objects.create(
            title="Second", description="x", is_converted=True
        )

        self.assertEqual(self.get_titles(), ["First"])

    def test_cache_uses_ttl_setting(self, _):
        with patch("videoflix_app.api.views.cache") as mock_cache:
            mock_cache.get.return_value = None
            self.get_titles()

        args = mock_cache.set.call_args.args
        self.assertEqual(args[0], "video_list:testserver")
        self.assertEqual(args[2], settings.CACHE_TTL)

    def test_cache_key_per_host(self, _):
        create_video(title="First", is_converted=True)
        self.get_titles()
        self.get_titles(HTTP_HOST="localhost")

        self.assertIsNotNone(cache.get("video_list:testserver"))
        self.assertIsNotNone(cache.get("video_list:localhost"))

    def test_unauthenticated_gets_no_cached_data(self, _):
        create_video(title="First", is_converted=True)
        self.get_titles()

        response = APIClient().get(self.url)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_save_clears_cache_after_commit(self, _):
        video = create_video(title="Old title", is_converted=True)
        self.get_titles()

        with self.captureOnCommitCallbacks(execute=True):
            video.title = "New title"
            video.save()

        self.assertIsNone(cache.get("video_list:testserver"))
        self.assertEqual(self.get_titles(), ["New title"])

    def test_delete_clears_cache_after_commit(self, _):
        video = create_video(title="Deleted", is_converted=True)
        self.get_titles()

        with self.captureOnCommitCallbacks(execute=True):
            video.delete()

        self.assertEqual(self.get_titles(), [])

    @patch("videoflix_app.api.tasks.create_thumbnail", return_value=None)
    @patch("videoflix_app.api.tasks.convert_to_hls")
    def test_conversion_clears_cache(self, _hls, _thumb, _enqueue):
        video = create_video(title="New video")
        self.assertEqual(self.get_titles(), [])

        convert_video(video.pk)

        self.assertEqual(self.get_titles(), ["New video"])

    def test_clear_only_removes_video_lists(self, _):
        cache.set("video_list:a", [1])
        cache.set("video_list:b", [2])
        cache.set("other_key", "keep")

        utils.clear_video_list_cache()

        self.assertIsNone(cache.get("video_list:a"))
        self.assertIsNone(cache.get("video_list:b"))
        self.assertEqual(cache.get("other_key"), "keep")
