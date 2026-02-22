from django.conf import settings
from django.db import models
from django.utils.text import slugify


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    avatar = models.FileField(upload_to="avatars/", null=True, blank=True)
    phone = models.CharField(max_length=32, blank=True, default="")
    telegram_url = models.URLField(blank=True, default="")

    def __str__(self):
        return f"Profile({self.user})"


class Course(models.Model):
    LEVELS = [
        ("beginner", "Базовый"),
        ("middle", "Middle"),
        ("advanced", "Advanced"),
    ]
    STATUSES = [
        ("open", "Открыт"),
        ("coming_soon", "Скоро"),
        ("archived", "Архив"),
    ]

    title = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True, default="")
    promo_image = models.FileField(upload_to="course_covers/", null=True, blank=True)
    sale_page_description = models.TextField(blank=True, default="")
    sale_image_1 = models.FileField(upload_to="course_sale/", null=True, blank=True)
    sale_image_2 = models.FileField(upload_to="course_sale/", null=True, blank=True)
    sale_image_3 = models.FileField(upload_to="course_sale/", null=True, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    level = models.CharField(max_length=20, choices=LEVELS, default="beginner")
    duration_weeks = models.PositiveSmallIntegerField(default=6)
    status = models.CharField(max_length=20, choices=STATUSES, default="open")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["title"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)[:50]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class Module(models.Model):
    course = models.ForeignKey(Course, related_name="modules", on_delete=models.CASCADE)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default="")
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.course}: {self.title}"


class Lesson(models.Model):
    LESSON_TYPES = [
        ("lecture", "Лекция"),
        ("homework", "Домашнее задание"),
        ("lab", "Практика"),
    ]
    module = models.ForeignKey(Module, related_name="lessons", on_delete=models.CASCADE)
    title = models.CharField(max_length=255)
    content = models.TextField()
    order = models.PositiveSmallIntegerField(default=1)
    lesson_type = models.CharField(max_length=20, choices=LESSON_TYPES, default="lecture")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.module}: {self.title}"


class LessonAttachment(models.Model):
    lesson = models.ForeignKey(Lesson, related_name="attachments", on_delete=models.CASCADE)
    file = models.FileField(upload_to="lesson_assets/")
    title = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]

    def __str__(self):
        return self.title or self.file.name


class Enrollment(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="enrollments", on_delete=models.CASCADE)
    course = models.ForeignKey(Course, related_name="enrollments", on_delete=models.CASCADE)
    selected_launch = models.ForeignKey(
        "CourseLaunch",
        related_name="enrollments",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    price_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "course")
        ordering = ["-created_at", "id"]

    def __str__(self):
        return f"{self.user} → {self.course}"


class CourseLaunch(models.Model):
    course = models.ForeignKey(Course, related_name="launches", on_delete=models.CASCADE)
    title = models.CharField(max_length=255, blank=True, default="")
    starts_at = models.DateField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts_at", "id"]

    def __str__(self):
        label = self.title or f"Запуск {self.starts_at}"
        return f"{self.course} · {label}"


class CuratorGroup(models.Model):
    curator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="curator_groups")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="curator_groups")
    launch = models.ForeignKey(CourseLaunch, on_delete=models.CASCADE, related_name="curator_groups")
    title = models.CharField(max_length=255, default="", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.title or f"{self.course} · {self.launch.starts_at}"


class CuratorGroupMember(models.Model):
    group = models.ForeignKey(CuratorGroup, on_delete=models.CASCADE, related_name="memberships")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="curator_memberships")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("group", "student")
        ordering = ["student__id"]

    def __str__(self):
        return f"{self.group} · {self.student}"


class CuratorGroupMessage(models.Model):
    group = models.ForeignKey(CuratorGroup, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="curator_group_messages")
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.group} · {self.author}"


class CuratorGroupMessageRead(models.Model):
    message = models.ForeignKey(CuratorGroupMessage, on_delete=models.CASCADE, related_name="reads")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="curator_group_message_reads")
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("message", "user")
        ordering = ["-read_at", "-id"]

    def __str__(self):
        return f"{self.user} read {self.message_id}"


class LessonProgress(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lesson_progress")
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="progress")
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "lesson")
        ordering = ["-completed_at", "-id"]

    def __str__(self):
        return f"{self.user} · {self.lesson}"
