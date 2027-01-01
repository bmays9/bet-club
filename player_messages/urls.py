from django.urls import path
from . import views

urlpatterns = [
    path("dismiss/", views.dismiss_reminder, name="dismiss_reminder"),
]
