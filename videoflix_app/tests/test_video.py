import os
import shutil
import tempfile
from unittest.mock import call, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from videoflix_app.api import utils
from videoflix_app.api.tasks import convert_video
from videoflix_app.models import Video


User = get_user_model()
TEMP_MEDIA_ROOT = tempfile.mkdtemp()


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


@override_settings(MEDIA_ROOT=TEMP_MEDIA_ROOT)
class MediaTestCase(TestCase):
    """Base class that keeps uploaded test files out of the real media."""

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
            create_video()

        mock_enqueue.assert_not_called()
        self.assertEqual(len(callbacks), 1)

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
