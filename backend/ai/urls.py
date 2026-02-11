from django.urls import path

from . import views

urlpatterns = [
    path("status/", views.AIStatus.as_view(), name="ai_status"),
    path("autocomplete/", views.Autocomplete.as_view(), name="ai_autocomplete"),
    path("generate/", views.GenerateDocument.as_view(), name="ai_generate"),
    path("generate/stream/", views.GenerateStream.as_view(), name="ai_generate_stream"),
]
