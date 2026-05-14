from django.test import TestCase
from datetime import date
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from courses.models import (
    Course, CourseLaunch, Enrollment, CuratorGroup, CuratorGroupMember,
    CuratorGroupMessage
)


class GroupChatApiIntegrationTests(TestCase):
    def test_group_chat_get_and_mark_read(self):
        curator = User.objects.create_user(username="cur", password="pass12345")
        student = User.objects.create_user(username="stu", password="pass12345")

        course = Course.objects.create(title="PM", slug="pm", status="open")
        launch = CourseLaunch.objects.create(course=course, starts_at=date.today())
        Enrollment.objects.create(user=student, course=course, selected_launch=launch)

        group = CuratorGroup.objects.create(curator=curator, course=course, launch=launch, title="PM-1")
        CuratorGroupMember.objects.create(group=group, student=student)
        CuratorGroupMessage.objects.create(group=group, author=curator, text="Первое сообщение")

        self.client.force_login(student)

        resp_get = self.client.get(reverse("api-group-chat"), {"course_id": course.id})
        self.assertEqual(resp_get.status_code, 200)
        self.assertEqual(resp_get.json()["count"], 1)
        self.assertEqual(resp_get.json()["unread_count"], 1)

        resp_mark = self.client.post(reverse("api-group-chat-mark-read"), {"course_id": course.id})
        self.assertEqual(resp_mark.status_code, 200)
        self.assertEqual(resp_mark.json()["ok"], True)

        resp_get2 = self.client.get(reverse("api-group-chat"), {"course_id": course.id})
        self.assertEqual(resp_get2.json()["unread_count"], 0)
