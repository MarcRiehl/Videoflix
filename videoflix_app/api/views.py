from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated

from videoflix_app.models import Video
from .serializers import VideoSerializer


class VideoListView(ListAPIView):

    queryset = Video.objects.filter(is_converted=True) # nur fertig konvertierte Videos werden ausgegeben
    serializer_class = VideoSerializer
    permission_classes = [IsAuthenticated]
