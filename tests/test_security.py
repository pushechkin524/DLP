import pytest
from datetime import date
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from courses.models import (
    Course,
    CourseLaunch,
    CourseReviewerAssignment,
    CuratorDirectMessage,
    CuratorGroup,
    CuratorGroupMember,
    Enrollment,
    Lesson,
    Module,
)
from learning.models import HomeworkSubmission


@pytest.fixture
def regular_user(db):
    return User.objects.create_user(
        username="user@test.local",
        email="user@test.local",
        password="pass12345",
    )


@pytest.fixture
def staff_user(db):
    return User.objects.create_user(
        username="admin@test.local",
        email="admin@test.local",
        password="pass12345",
        is_staff=True,
    )


@pytest.fixture
def superuser(db):
    return User.objects.create_superuser(
        username="root@test.local",
        email="root@test.local",
        password="pass12345",
    )


@pytest.fixture
def reviewer_user(db):
    user = User.objects.create_user(
        username="review@test.local",
        email="review@test.local",
        password="pass12345",
    )
    group, _ = Group.objects.get_or_create(name="reviewer")
    user.groups.add(group)
    return user


@pytest.fixture
def second_reviewer_user(db):
    user = User.objects.create_user(
        username="review2@test.local",
        email="review2@test.local",
        password="pass12345",
    )
    group, _ = Group.objects.get_or_create(name="reviewer")
    user.groups.add(group)
    return user


@pytest.fixture
def curator_user(db):
    user = User.objects.create_user(
        username="curator@test.local",
        email="curator@test.local",
        password="pass12345",
    )
    group, _ = Group.objects.get_or_create(name="curator")
    user.groups.add(group)
    return user


@pytest.fixture
def course_with_lessons(db):
    course = Course.objects.create(title="Security Course", slug="security-course", status="open")
    module = Module.objects.create(course=course, title="M1", order=1)
    lesson = Lesson.objects.create(module=module, title="L1", content="lesson text", order=1, lesson_type="lecture")
    hw_lesson = Lesson.objects.create(module=module, title="HW1", content="homework text", order=2, lesson_type="homework")
    return {
        "course": course,
        "module": module,
        "lesson": lesson,
        "hw_lesson": hw_lesson,
    }


def enroll(user, course):
    launch = CourseLaunch.objects.create(course=course, starts_at=date.today())
    return Enrollment.objects.create(user=user, course=course, selected_launch=launch)


@pytest.mark.django_db
def test_reviewer_queue_forbidden_for_regular_user(client, regular_user):
    client.force_login(regular_user)

    resp = client.get(reverse("reviewer-queue"))

    assert resp.status_code == 403


@pytest.mark.django_db
def test_admin_stats_redirected_for_non_staff_user(client, regular_user):
    client.force_login(regular_user)

    resp = client.get(reverse("admin-stats"))

    assert resp.status_code == 302
    assert resp.url == reverse("dashboard")


@pytest.mark.django_db
def test_admin_users_redirected_for_staff_but_not_superuser(client, staff_user):
    client.force_login(staff_user)

    resp = client.get(reverse("admin-users"))

    assert resp.status_code == 302
    assert resp.url == reverse("dashboard")


@pytest.mark.django_db
def test_superuser_cannot_change_own_role_via_admin_users_screen(client, superuser):
    client.force_login(superuser)

    resp = client.post(
        reverse("admin-users"),
        {
            "user_id": str(superuser.id),
            "role": "student",
        },
        follow=True,
    )

    superuser.refresh_from_db()
    assert resp.status_code == 200
    assert superuser.is_superuser is True


@pytest.mark.django_db
def test_api_group_chat_forbidden_without_course_access(client, regular_user, course_with_lessons):
    client.force_login(regular_user)
    course = course_with_lessons["course"]

    resp = client.get(reverse("api-group-chat"), {"course_id": course.id})

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Forbidden"


@pytest.mark.django_db
def test_api_notes_post_forbidden_without_lesson_access(client, regular_user, course_with_lessons):
    client.force_login(regular_user)
    lesson = course_with_lessons["lesson"]

    resp = client.post(
        reverse("api-notes"),
        {
            "lesson_id": str(lesson.id),
            "text": "secret note",
            "context": "ctx",
        },
    )

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Forbidden"


@pytest.mark.django_db
def test_api_group_chat_mark_read_rejects_get_method(client, regular_user):
    client.force_login(regular_user)

    resp = client.get(reverse("api-group-chat-mark-read"))

    assert resp.status_code == 405
    assert resp.json()["detail"] == "Method not allowed"


@pytest.mark.django_db
def test_homework_workspace_denied_without_enrollment(client, regular_user, course_with_lessons):
    client.force_login(regular_user)
    hw_lesson = course_with_lessons["hw_lesson"]
    course = course_with_lessons["course"]

    resp = client.get(reverse("homework-workspace", kwargs={"pk": hw_lesson.id}))

    assert resp.status_code == 302
    assert resp.url == reverse("course-detail", kwargs={"slug": course.slug})


@pytest.mark.django_db
def test_reviewer_can_read_lesson_without_buying_course(client, reviewer_user, course_with_lessons):
    CourseReviewerAssignment.objects.create(course=course_with_lessons["course"], reviewer=reviewer_user)
    client.force_login(reviewer_user)
    lesson = course_with_lessons["lesson"]

    resp = client.get(reverse("lesson-detail", kwargs={"pk": lesson.id}))

    assert resp.status_code == 200
    assert lesson.title.encode() in resp.content


@pytest.mark.django_db
def test_reviewer_cannot_read_unassigned_course_lesson(client, reviewer_user, course_with_lessons):
    client.force_login(reviewer_user)
    lesson = course_with_lessons["lesson"]

    resp = client.get(reverse("lesson-detail", kwargs={"pk": lesson.id}))

    assert resp.status_code == 302
    assert resp.url == reverse("reviewer-courses")


@pytest.mark.django_db
def test_reviewer_dashboard_redirects_to_review_queue(client, reviewer_user):
    client.force_login(reviewer_user)

    resp = client.get(reverse("dashboard"))

    assert resp.status_code == 302
    assert resp.url == reverse("reviewer-queue")


@pytest.mark.django_db
def test_reviewer_courses_page_only_shows_assigned_courses(client, reviewer_user):
    assigned = Course.objects.create(title="Assigned Course", slug="assigned-course", status="open")
    other = Course.objects.create(title="Other Course", slug="other-course", status="open")
    CourseReviewerAssignment.objects.create(course=assigned, reviewer=reviewer_user)
    client.force_login(reviewer_user)

    resp = client.get(reverse("reviewer-courses"))

    assert resp.status_code == 200
    assert assigned.title.encode() in resp.content
    assert other.title.encode() not in resp.content


@pytest.mark.django_db
def test_homework_submit_assigns_least_loaded_course_reviewer(
    client,
    regular_user,
    reviewer_user,
    second_reviewer_user,
    course_with_lessons,
):
    course = course_with_lessons["course"]
    hw_lesson = course_with_lessons["hw_lesson"]
    enroll(regular_user, course)
    CourseReviewerAssignment.objects.create(course=course, reviewer=reviewer_user)
    CourseReviewerAssignment.objects.create(course=course, reviewer=second_reviewer_user)

    for idx in range(10):
        student = User.objects.create_user(username=f"busy{idx}@test.local")
        HomeworkSubmission.objects.create(
            student=student,
            lesson=hw_lesson,
            reviewer=reviewer_user,
            submission_url=f"https://example.com/busy-{idx}",
            status=HomeworkSubmission.STATUS_SUBMITTED,
        )
    for idx in range(3):
        student = User.objects.create_user(username=f"light{idx}@test.local")
        HomeworkSubmission.objects.create(
            student=student,
            lesson=hw_lesson,
            reviewer=second_reviewer_user,
            submission_url=f"https://example.com/light-{idx}",
            status=HomeworkSubmission.STATUS_SUBMITTED,
        )

    client.force_login(regular_user)
    resp = client.post(
        reverse("homework-workspace", kwargs={"pk": hw_lesson.id}),
        {"action": "submit", "submission_url": "https://example.com/new-work"},
    )

    assert resp.status_code == 302
    submission = HomeworkSubmission.objects.get(student=regular_user, lesson=hw_lesson)
    assert submission.reviewer == second_reviewer_user


@pytest.mark.django_db
def test_reviewer_queue_only_shows_assigned_submissions(
    client,
    reviewer_user,
    second_reviewer_user,
    course_with_lessons,
):
    hw_lesson = course_with_lessons["hw_lesson"]
    mine_student = User.objects.create_user(username="mine@test.local")
    other_student = User.objects.create_user(username="other@test.local")
    mine = HomeworkSubmission.objects.create(
        student=mine_student,
        lesson=hw_lesson,
        reviewer=reviewer_user,
        submission_url="https://example.com/mine",
        status=HomeworkSubmission.STATUS_SUBMITTED,
    )
    other = HomeworkSubmission.objects.create(
        student=other_student,
        lesson=hw_lesson,
        reviewer=second_reviewer_user,
        submission_url="https://example.com/other",
        status=HomeworkSubmission.STATUS_SUBMITTED,
    )

    client.force_login(reviewer_user)
    resp = client.get(reverse("reviewer-queue"))

    assert resp.status_code == 200
    assert b"mine@test.local" in resp.content
    assert b"other@test.local" not in resp.content
    assert other.id != mine.id


@pytest.mark.django_db
def test_reviewer_cannot_open_submission_assigned_to_another_reviewer(
    client,
    reviewer_user,
    second_reviewer_user,
    course_with_lessons,
):
    hw_lesson = course_with_lessons["hw_lesson"]
    student = User.objects.create_user(username="student-hw@test.local")
    submission = HomeworkSubmission.objects.create(
        student=student,
        lesson=hw_lesson,
        reviewer=second_reviewer_user,
        submission_url="https://example.com/work",
        status=HomeworkSubmission.STATUS_SUBMITTED,
    )

    client.force_login(reviewer_user)
    resp = client.get(reverse("reviewer-submission", kwargs={"submission_id": submission.id}))

    assert resp.status_code == 403


@pytest.mark.django_db
def test_reviewer_sees_lesson_specific_instructions(client, reviewer_user, course_with_lessons):
    hw_lesson = course_with_lessons["hw_lesson"]
    hw_lesson.reviewer_instructions = "Критерии приемки: проверьте декомпозицию."
    hw_lesson.save(update_fields=["reviewer_instructions"])
    student = User.objects.create_user(username="guided@test.local")
    submission = HomeworkSubmission.objects.create(
        student=student,
        lesson=hw_lesson,
        reviewer=reviewer_user,
        submission_url="https://example.com/work",
        status=HomeworkSubmission.STATUS_SUBMITTED,
    )

    client.force_login(reviewer_user)
    resp = client.get(f"{reverse('reviewer-submission', kwargs={'submission_id': submission.id})}?tab=guide")

    assert resp.status_code == 200
    assert "Критерии приемки".encode() in resp.content


@pytest.mark.django_db
def test_archived_course_hidden_for_regular_user(client, regular_user):
    course = Course.objects.create(title="Archived", slug="archived-course", status="archived")
    client.force_login(regular_user)

    resp = client.get(reverse("course-detail", kwargs={"slug": course.slug}))

    assert resp.status_code == 302
    assert resp.url == reverse("dashboard")


@pytest.mark.django_db
def test_csrf_protection_blocks_login_post_without_token():
    csrf_client = Client(enforce_csrf_checks=True)

    resp = csrf_client.post(
        reverse("home"),
        {
            "action": "login",
            "email": "any@test.local",
            "password": "badpass",
        },
    )

    assert resp.status_code == 403


@pytest.mark.django_db
def test_signup_requires_ru_phone_and_policy(client):
    resp = client.post(
        reverse("home"),
        {
            "action": "signup",
            "last_name": "Иванов",
            "first_name": "Иван",
            "middle_name": "Иванович",
            "email": "new-user@test.local",
            "phone": "89991234567",
            "password": "Pass12345!",
            "policy_accepted": "on",
        },
    )

    assert resp.status_code == 200
    assert not User.objects.filter(username="new-user@test.local").exists()


@pytest.mark.django_db
def test_signup_saves_full_name_middle_name_and_phone(client):
    resp = client.post(
        reverse("home"),
        {
            "action": "signup",
            "last_name": "Петров",
            "first_name": "Петр",
            "middle_name": "Петрович",
            "email": "petrov@test.local",
            "phone": "+7 999 123-45-67",
            "password": "Pass12345!",
            "policy_accepted": "on",
        },
    )

    assert resp.status_code == 302
    user = User.objects.get(username="petrov@test.local")
    assert user.first_name == "Петр"
    assert user.last_name == "Петров"
    assert user.profile.middle_name == "Петрович"
    assert user.profile.phone == "+7 999 123-45-67"


@pytest.mark.django_db
def test_paid_course_access_creates_single_launch_group(client, regular_user, curator_user, course_with_lessons, settings):
    settings.YOOKASSA_TEST_MODE = True
    course = course_with_lessons["course"]
    launch = CourseLaunch.objects.create(course=course, starts_at=date.today(), curator=curator_user)
    client.force_login(regular_user)

    payment_resp = client.post(reverse("course-buy", kwargs={"slug": course.slug}), {"launch_id": str(launch.id)})
    assert payment_resp.status_code == 200
    payment = regular_user.course_payments.get(course=course)

    resp = client.post(reverse("course-payment-stub-confirm", kwargs={"payment_id": payment.id}))

    assert resp.status_code == 200
    group = CuratorGroup.objects.get(course=course, launch=launch)
    assert group.curator == curator_user
    assert CuratorGroupMember.objects.filter(group=group, student=regular_user).exists()


@pytest.mark.django_db
def test_student_can_send_direct_message_to_curator(client, regular_user, curator_user, course_with_lessons):
    course = course_with_lessons["course"]
    launch = CourseLaunch.objects.create(course=course, starts_at=date.today(), curator=curator_user)
    Enrollment.objects.create(user=regular_user, course=course, selected_launch=launch)
    group = CuratorGroup.objects.create(course=course, launch=launch, curator=curator_user)
    CuratorGroupMember.objects.create(group=group, student=regular_user)
    client.force_login(regular_user)

    resp = client.post(
        reverse("api-curator-direct-chat"),
        {"course_id": str(course.id), "text": "Здравствуйте, нужен совет."},
    )

    assert resp.status_code == 200
    assert CuratorDirectMessage.objects.filter(group=group, student=regular_user, text__contains="совет").exists()


@pytest.mark.django_db
def test_curator_can_transfer_student_to_another_launch(client, regular_user, curator_user, course_with_lessons):
    course = course_with_lessons["course"]
    launch_old = CourseLaunch.objects.create(course=course, starts_at=date.today(), curator=curator_user)
    launch_new = CourseLaunch.objects.create(course=course, starts_at=date.today().replace(day=min(date.today().day, 20)), curator=curator_user)
    enrollment = Enrollment.objects.create(user=regular_user, course=course, selected_launch=launch_old)
    group_old = CuratorGroup.objects.create(course=course, launch=launch_old, curator=curator_user)
    member = CuratorGroupMember.objects.create(group=group_old, student=regular_user)
    client.force_login(curator_user)

    resp = client.post(
        reverse("curator-group-detail", kwargs={"group_id": group_old.id}),
        {
            "action": "transfer_member",
            "member_id": str(member.id),
            "launch_id": str(launch_new.id),
        },
    )

    assert resp.status_code == 302
    enrollment.refresh_from_db()
    assert enrollment.selected_launch == launch_new
    group_new = CuratorGroup.objects.get(course=course, launch=launch_new)
    assert CuratorGroupMember.objects.filter(group=group_new, student=regular_user).exists()
