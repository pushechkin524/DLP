from django.contrib import admin

from .models import HomeworkChatMessage, HomeworkSubmission, LessonNote


@admin.register(HomeworkSubmission)
class HomeworkSubmissionAdmin(admin.ModelAdmin):
    list_display = (
        "lesson",
        "student",
        "reviewer",
        "status",
        "submitted_at",
        "review_started_at",
        "reviewed_at",
    )
    list_filter = ("status", "submitted_at", "review_started_at")
    search_fields = ("student__username", "student__email", "lesson__title", "lesson__module__course__title")


@admin.register(HomeworkChatMessage)
class HomeworkChatMessageAdmin(admin.ModelAdmin):
    list_display = ("submission", "sender", "created_at")
    list_filter = ("created_at",)
    search_fields = ("submission__lesson__title", "sender__username", "text")


@admin.register(LessonNote)
class LessonNoteAdmin(admin.ModelAdmin):
    list_display = ("lesson", "user", "created_at")
    list_filter = ("created_at",)
    search_fields = ("lesson__title", "lesson__module__course__title", "user__username", "text")
