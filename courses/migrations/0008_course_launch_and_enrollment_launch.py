from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0007_course_sale_page_fields"),
    ]

    operations = [
        migrations.CreateModel(
            name="CourseLaunch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(blank=True, default="", max_length=255)),
                ("starts_at", models.DateField()),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "course",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="launches", to="courses.course"),
                ),
            ],
            options={"ordering": ["starts_at", "id"]},
        ),
        migrations.AddField(
            model_name="enrollment",
            name="selected_launch",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="enrollments", to="courses.courselaunch"),
        ),
    ]
