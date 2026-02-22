from django import forms

from .models import Course, CourseLaunch, Lesson
from .models import LessonAttachment
from .models import Module


class CourseForm(forms.ModelForm):
    slug = forms.SlugField(required=False, help_text="Оставьте пустым, чтобы сгенерировать автоматически.")

    class Meta:
        model = Course
        fields = ["title", "slug", "description", "promo_image", "price", "level", "duration_weeks", "status"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "price": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        }


class ModuleForm(forms.ModelForm):
    class Meta:
        model = Module
        fields = ["title", "description", "order"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "order": forms.NumberInput(attrs={"min": "1"}),
        }


class LessonForm(forms.ModelForm):
    class Meta:
        model = Lesson
        fields = ["title", "lesson_type", "content", "order"]
        widgets = {
            "content": forms.Textarea(attrs={"rows": 10}),
        }


class LessonAttachmentForm(forms.ModelForm):
    class Meta:
        model = LessonAttachment
        fields = ["file", "title"]


class CourseSalePageForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ["sale_page_description", "sale_image_1", "sale_image_2", "sale_image_3"]
        widgets = {
            "sale_page_description": forms.Textarea(attrs={"rows": 8}),
        }


class CourseLaunchForm(forms.ModelForm):
    class Meta:
        model = CourseLaunch
        fields = ["title", "starts_at", "is_active"]
        widgets = {
            "starts_at": forms.DateInput(attrs={"type": "date"}),
        }
