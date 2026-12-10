from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated

from videoflix_app.models import Video
from .serializers import VideoSerializer


class VideoListView(ListAPIView):

    queryset = Video.objects.all()
    serializer_class = VideoSerializer
    permission_classes = [IsAuthenticated]
