from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0005_enrollment"),
    ]

    operations = [
        migrations.AddField(
            model_name="course",
            name="promo_image",
            field=models.FileField(blank=True, null=True, upload_to="course_covers/"),
        ),
    ]
