from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import DismissedReminder
from .reminders import get_reminders


@login_required
@require_POST
def dismiss_reminder(request):
    key = request.POST.get("key", "")
    if any(r.key == key and r.dismiss for r in get_reminders(request.user)):
        DismissedReminder.objects.get_or_create(user=request.user, key=key)
    back = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(back, {request.get_host()}, request.is_secure()):
        back = "index"
    return redirect(back)
