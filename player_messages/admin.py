from django.contrib import admin
from django_summernote.admin import SummernoteModelAdmin
from .models import DismissedReminder, MessageTemplate, News, PlayerMessage


@admin.register(News)
class NewsAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'group', 'game', 'text', 'receiver')
    search_fields = ['text', 'group__name']
    list_filter = ('game', 'group')


@admin.register(DismissedReminder)
class DismissedReminderAdmin(admin.ModelAdmin):
    list_display = ('user', 'key', 'created_at')


# The old messages, which the site no longer uses

@admin.register(MessageTemplate)
class MessageTemplateAdmin(SummernoteModelAdmin):
    list_display = ('code', 'audience', 'template_group', 'template_self')
    search_fields = ['code']
    list_filter = ('code', 'audience')

@admin.register(PlayerMessage)
class PlayerMessageAdmin(SummernoteModelAdmin):
    list_display = ('group', 'code', 'audience', 'receiver', 'actor', 'message', 'created_at')
    search_fields = ['group__name', 'audience', 'actor__username']
    list_filter = ('code', 'audience')
