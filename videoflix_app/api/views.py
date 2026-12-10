from rest_framework.views import APIView
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from videoflix_app.models import Video
from .serializers import VideoSerializer

class VideoListView(ListAPIView):

    queryset = Video.objects.all()
    serializer_class = VideoSerializer
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
