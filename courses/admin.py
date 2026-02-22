from django.contrib import admin

from .models import (
    Course,
    CourseLaunch,
    CuratorGroup,
    CuratorGroupMember,
    CuratorGroupMessage,
    CuratorGroupMessageRead,
    Enrollment,
    Lesson,
    LessonProgress,
    Module,
    Profile,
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


@admin.register(Module)
class ModuleAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "order")
    inlines = [LessonInline]


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("title", "module", "lesson_type", "order")


@admin.register(CourseLaunch)
class CourseLaunchAdmin(admin.ModelAdmin):
    list_display = ("course", "title", "starts_at", "is_active")
    list_filter = ("is_active", "starts_at")
    search_fields = ("course__title", "title")


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("user", "course", "selected_launch", "price_paid", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__username", "user__email", "course__title")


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


@admin.register(LessonProgress)
class LessonProgressAdmin(admin.ModelAdmin):
    list_display = ("user", "lesson", "completed_at")
    list_filter = ("completed_at",)
    search_fields = ("user__username", "lesson__title", "lesson__module__course__title")
