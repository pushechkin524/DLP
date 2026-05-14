from django.contrib import admin

from .models import (
    Course,
    CourseLaunch,
    CoursePayment,
    CourseReviewerAssignment,
    CuratorGroup,
    CuratorDirectMessage,
    CuratorGroupMember,
    CuratorGroupMessage,
    CuratorGroupMessageRead,
    Enrollment,
    Lesson,
    LessonProgress,
    Module,
    Profile,
    SupportMessage,
    SupportTicket,
)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "phone")


class LessonInline(admin.TabularInline):
    model = Lesson
    extra = 1


class ModuleInline(admin.TabularInline):
    model = Module
    extra = 1


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("title", "level", "status", "duration_weeks")
    prepopulated_fields = {"slug": ("title",)}
    inlines = [ModuleInline]


@admin.register(CourseReviewerAssignment)
class CourseReviewerAssignmentAdmin(admin.ModelAdmin):
    list_display = ("course", "reviewer", "assigned_at")
    list_filter = ("course", "assigned_at")
    search_fields = ("course__title", "reviewer__username", "reviewer__email")


@admin.register(Module)
class ModuleAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "order")
    inlines = [LessonInline]


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("title", "module", "lesson_type", "order")


@admin.register(CourseLaunch)
class CourseLaunchAdmin(admin.ModelAdmin):
    list_display = ("course", "title", "starts_at", "curator", "is_active")
    list_filter = ("is_active", "starts_at")
    search_fields = ("course__title", "title")


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("user", "course", "selected_launch", "price_paid", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__username", "user__email", "course__title")


@admin.register(CoursePayment)
class CoursePaymentAdmin(admin.ModelAdmin):
    list_display = ("course", "user", "amount", "currency", "status", "paid", "created_at")
    list_filter = ("status", "paid", "created_at")
    search_fields = ("user__username", "user__email", "course__title", "yookassa_payment_id")
    readonly_fields = (
        "yookassa_payment_id",
        "idempotence_key",
        "confirmation_url",
        "confirmation_token",
        "raw_response",
    )


@admin.register(CuratorGroup)
class CuratorGroupAdmin(admin.ModelAdmin):
    list_display = ("title", "curator", "course", "launch", "created_at")
    list_filter = ("created_at", "course")
    search_fields = ("title", "curator__username", "course__title")


@admin.register(CuratorGroupMember)
class CuratorGroupMemberAdmin(admin.ModelAdmin):
    list_display = ("group", "student", "added_at")
    list_filter = ("added_at",)
    search_fields = ("group__title", "student__username", "student__email")


@admin.register(CuratorGroupMessage)
class CuratorGroupMessageAdmin(admin.ModelAdmin):
    list_display = ("group", "author", "created_at")
    list_filter = ("created_at", "group")
    search_fields = ("group__title", "author__username", "text")


@admin.register(CuratorGroupMessageRead)
class CuratorGroupMessageReadAdmin(admin.ModelAdmin):
    list_display = ("message", "user", "read_at")
    list_filter = ("read_at",)
    search_fields = ("user__username", "message__group__title")


@admin.register(CuratorDirectMessage)
class CuratorDirectMessageAdmin(admin.ModelAdmin):
    list_display = ("group", "student", "author", "created_at")
    list_filter = ("created_at", "group")
    search_fields = ("group__title", "student__username", "author__username", "text")


@admin.register(LessonProgress)
class LessonProgressAdmin(admin.ModelAdmin):
    list_display = ("user", "lesson", "completed_at")
    list_filter = ("completed_at",)
    search_fields = ("user__username", "lesson__title", "lesson__module__course__title")


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("subject", "user", "email", "status", "updated_at", "created_at")
    list_filter = ("status", "created_at", "updated_at")
    search_fields = ("subject", "name", "email", "user__username", "messages__text")


@admin.register(SupportMessage)
class SupportMessageAdmin(admin.ModelAdmin):
    list_display = ("ticket", "author", "is_staff_reply", "created_at")
    list_filter = ("is_staff_reply", "created_at")
    search_fields = ("ticket__subject", "author__username", "text")
