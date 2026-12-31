"""
{% static_version 'css/x.css' %}: like {% static %}, plus a code that changes
with the file, so browsers never pair a new page with styling they kept from
before.
"""
import hashlib
import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()
_versions = {}  # path -> (modified, size, version)


@register.simple_tag
def static_version(path):
    url = static(path)
    found = finders.find(path)
    if not found:
        return url
    info = os.stat(found)
    kept = _versions.get(path)
    if not kept or kept[:2] != (info.st_mtime, info.st_size):
        with open(found, "rb") as file:
            version = hashlib.md5(file.read(), usedforsecurity=False).hexdigest()[:8]
        kept = _versions[path] = (info.st_mtime, info.st_size, version)
    return f"{url}?v={kept[2]}"
