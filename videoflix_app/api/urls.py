from django.urls import path
from .views import VideosListView

urlpatterns = [
    path("video/", VideosListView.as_view(), name="list_videos"),
]