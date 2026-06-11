import uuid

from django.conf import settings
from django.db import models


class Document(models.Model):
    """A document the user generated or wrote. `content` is the page HTML; only its owner can ever read or change it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_documents")
    title = models.CharField(max_length=200, default="Untitled")
    topic = models.CharField(max_length=300, blank=True, default="")
    style = models.CharField(max_length=20, blank=True, default="")
    words = models.PositiveIntegerField(default=0)
    pages = models.PositiveSmallIntegerField(default=1)
    content = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title
