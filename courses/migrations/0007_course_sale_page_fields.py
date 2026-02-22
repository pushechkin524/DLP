from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0006_course_promo_image"),
    ]

    operations = [
        migrations.AddField(
            model_name="course",
            name="sale_image_1",
            field=models.FileField(blank=True, null=True, upload_to="course_sale/"),
        ),
        migrations.AddField(
            model_name="course",
            name="sale_image_2",
            field=models.FileField(blank=True, null=True, upload_to="course_sale/"),
        ),
        migrations.AddField(
            model_name="course",
            name="sale_image_3",
            field=models.FileField(blank=True, null=True, upload_to="course_sale/"),
        ),
        migrations.AddField(
            model_name="course",
            name="sale_page_description",
            field=models.TextField(blank=True, default=""),
        ),
    ]
