from django.conf import settings
from django.db import models


class HomeworkSubmission(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_SUBMITTED = "submitted"
    STATUS_IN_REVIEW = "in_review"
    STATUS_CHANGES = "changes_requested"
    STATUS_APPROVED = "approved"
    STATUS_CANCELED = "canceled"

    STATUSES = [
        (STATUS_DRAFT, "Черновик"),
        (STATUS_SUBMITTED, "Отправлено"),
        (STATUS_IN_REVIEW, "На проверке"),
        (STATUS_CHANGES, "Нужны правки"),
        (STATUS_APPROVED, "Принято"),
        (STATUS_CANCELED, "Отменено"),
    ]

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="homework_submissions")
    lesson = models.ForeignKey("courses.Lesson", on_delete=models.CASCADE, related_name="homework_submissions")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="homework_reviews",
    )

    submission_url = models.URLField(blank=True, default="")
    status = models.CharField(max_length=24, choices=STATUSES, default=STATUS_DRAFT)
    reviewer_comment = models.TextField(blank=True, default="")

    submitted_at = models.DateTimeField(null=True, blank=True)
    review_started_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    canceled_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "lesson")
        ordering = ["updated_at", "id"]

    def __str__(self):
        return f"{self.student} / {self.lesson} / {self.status}"

    @property
    def can_cancel(self):
        return self.status == self.STATUS_SUBMITTED and not self.review_started_at


class HomeworkChatMessage(models.Model):
    submission = models.ForeignKey(HomeworkSubmission, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="homework_messages")
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.sender}: {self.text[:40]}"


class LessonNote(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lesson_notes")
    lesson = models.ForeignKey("courses.Lesson", on_delete=models.CASCADE, related_name="notes")
    text = models.TextField()
    context = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.user} · {self.lesson}: {self.text[:40]}"
