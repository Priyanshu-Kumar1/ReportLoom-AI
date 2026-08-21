from django.contrib import admin
from django.urls import path
from django.urls import include
from projectmanager import urls as projectmanager_urls
from authentication import urls as authentication_urls



urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/projectmanager/', include(projectmanager_urls)),

    path('api/auth/', include(authentication_urls)),
    path('api/llm/', include('llm.urls')),
    path('api/ai/', include('ai.urls')),
]

# Hosted demo: the same service also serves the exported website (SITE_DIR), after every API route
from django.conf import settings as _settings
if _settings.SITE_DIR:
    from django.urls import re_path
    from .site import serve_site
    urlpatterns += [re_path(r'^(?P<path>.*)$', serve_site)]
