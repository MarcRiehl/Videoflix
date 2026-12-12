
from django.db import models


class Video(models.Model):

    CATEGORY_CHOICES = [
        ("Action", "Action"),
        ("Comedy", "Comedy"),
        ("Drama", "Drama"),
        ("Documentary", "Documentary"),
        ("Fantasy", "Fantasy"),
        ("Horror", "Horror"),
        ("Sci-Fi", "Sci-Fi"),
        ('Uncategorized', 'Uncategorized'),
    ]

    created_at = models.DateTimeField(auto_now_add=True)
    title = models.CharField(max_length=255)
    description = models.TextField()
    thumbnail_url = models.ImageField(upload_to="thumbnails/", blank=True)
    video_file = models.FileField(upload_to="videos/")
    category = models.CharField(
        max_length=100,
        choices=CATEGORY_CHOICES,
        default="Uncategorized",
    )
    is_converted = models.BooleanField(default=False)

    def __str__(self):
        return self.title
