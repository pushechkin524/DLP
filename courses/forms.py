from django import forms
from django.contrib.auth.models import Group, User
from django.db.models import Q

from .models import Course, CourseLaunch, Lesson
from .models import LessonAttachment
from .models import Module


class CourseForm(forms.ModelForm):
    slug = forms.SlugField(
        label="Адрес курса (slug)",
        required=False,
        help_text="Оставьте пустым, чтобы сгенерировать автоматически.",
    )

    class Meta:
        model = Course
        fields = ["title", "slug", "description", "promo_image", "price", "level", "duration_weeks", "status"]
        labels = {
            "title": "Название курса",
            "description": "Описание курса",
            "promo_image": "Обложка курса",
            "price": "Стоимость",
            "level": "Уровень сложности",
            "duration_weeks": "Длительность в неделях",
            "status": "Статус курса",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "price": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        }


class ModuleForm(forms.ModelForm):
    class Meta:
        model = Module
        fields = ["title", "description", "order"]
        labels = {
            "title": "Название модуля",
            "description": "Описание модуля",
            "order": "Порядок отображения",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "order": forms.NumberInput(attrs={"min": "1"}),
        }


class LessonForm(forms.ModelForm):
    class Meta:
        model = Lesson
        fields = ["title", "lesson_type", "content", "reviewer_instructions", "order"]
        labels = {
            "title": "Название урока",
            "lesson_type": "Тип урока",
            "content": "Содержание урока",
            "reviewer_instructions": "Инструкция для ревьюера",
            "order": "Порядок отображения",
        }
        widgets = {
            "content": forms.Textarea(attrs={"rows": 10}),
            "reviewer_instructions": forms.Textarea(attrs={"rows": 6}),
        }


class LessonAttachmentForm(forms.ModelForm):
    class Meta:
        model = LessonAttachment
        fields = ["file", "title"]
        labels = {
            "file": "Файл",
            "title": "Название файла",
        }


class CourseSalePageForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ["sale_page_description", "sale_image_1", "sale_image_2", "sale_image_3"]
        labels = {
            "sale_page_description": "Описание продающей страницы",
            "sale_image_1": "Изображение 1",
            "sale_image_2": "Изображение 2",
            "sale_image_3": "Изображение 3",
        }
        widgets = {
            "sale_page_description": forms.Textarea(attrs={"rows": 8}),
        }


class CourseLaunchForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        curator_group, _ = Group.objects.get_or_create(name="curator")
        self.fields["curator"].queryset = (
            User.objects.filter(is_active=True)
            .filter(Q(groups=curator_group) | Q(is_staff=True))
            .distinct()
            .order_by("username")
        )
        self.fields["curator"].empty_label = "Куратор не выбран"

    class Meta:
        model = CourseLaunch
        fields = ["title", "starts_at", "curator", "is_active"]
        labels = {
            "title": "Название запуска",
            "starts_at": "Дата старта",
            "curator": "Куратор запуска",
            "is_active": "Активен",
        }
        widgets = {
            "starts_at": forms.DateInput(attrs={"type": "date"}),
        }
