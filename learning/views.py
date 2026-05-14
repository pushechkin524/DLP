from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from datetime import datetime

from courses.models import CourseReviewerAssignment, Enrollment, Lesson, LessonProgress

from .models import HomeworkChatMessage, HomeworkSubmission


def _is_reviewer(user):
    return user.is_staff or user.groups.filter(name="reviewer").exists()


def _reviewer_can_access_submission(user, submission):
    if user.is_staff or user.is_superuser:
        return True
    return submission.reviewer_id == user.id


def _select_reviewer_for_lesson(lesson):
    active_statuses = [
        HomeworkSubmission.STATUS_SUBMITTED,
        HomeworkSubmission.STATUS_IN_REVIEW,
    ]
    assignments = (
        CourseReviewerAssignment.objects.select_related("reviewer")
        .filter(course=lesson.module.course, reviewer__is_active=True)
        .annotate(
            active_reviews=Count(
                "reviewer__homework_reviews",
                filter=Q(
                    reviewer__homework_reviews__status__in=active_statuses,
                    reviewer__homework_reviews__lesson__module__course=lesson.module.course,
                ),
            )
        )
        .order_by("active_reviews", "assigned_at", "reviewer__id")
    )
    assignment = assignments.first()
    return assignment.reviewer if assignment else None


def _status_progress(status):
    steps = [
        (HomeworkSubmission.STATUS_DRAFT, "Черновик"),
        (HomeworkSubmission.STATUS_SUBMITTED, "Отправлено"),
        (HomeworkSubmission.STATUS_IN_REVIEW, "На проверке"),
        (HomeworkSubmission.STATUS_APPROVED, "Принято"),
    ]
    if status == HomeworkSubmission.STATUS_CHANGES:
        return [
            (HomeworkSubmission.STATUS_DRAFT, "Черновик"),
            (HomeworkSubmission.STATUS_SUBMITTED, "Отправлено"),
            (HomeworkSubmission.STATUS_IN_REVIEW, "На проверке"),
            (HomeworkSubmission.STATUS_CHANGES, "Нужны правки"),
        ]
    if status == HomeworkSubmission.STATUS_CANCELED:
        return [
            (HomeworkSubmission.STATUS_DRAFT, "Черновик"),
            (HomeworkSubmission.STATUS_SUBMITTED, "Отправлено"),
            (HomeworkSubmission.STATUS_CANCELED, "Отменено"),
        ]
    return steps


@login_required
def homework_workspace(request, pk):
    lesson = get_object_or_404(Lesson.objects.select_related("module__course"), pk=pk, lesson_type="homework")

    enrollment = Enrollment.objects.select_related("selected_launch").filter(
        user=request.user,
        course=lesson.module.course,
    ).first()
    if not enrollment:
        messages.error(request, "Доступ к домашнему заданию только для записанных на курс.")
        return redirect("course-detail", slug=lesson.module.course.slug)
    if (
        enrollment.selected_launch
        and enrollment.selected_launch.starts_at > datetime.utcnow().date()
        and not request.user.is_staff
    ):
        messages.info(
            request,
            f"Домашние задания откроются {enrollment.selected_launch.starts_at.strftime('%d.%m.%Y')}.",
        )
        return redirect("course-detail", slug=lesson.module.course.slug)

    submission, _ = HomeworkSubmission.objects.get_or_create(student=request.user, lesson=lesson)

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "submit":
            url = (request.POST.get("submission_url") or "").strip()
            if not url:
                messages.error(request, "Добавьте ссылку на работу перед отправкой.")
            else:
                submission.submission_url = url
                submission.status = HomeworkSubmission.STATUS_SUBMITTED
                submission.reviewer = _select_reviewer_for_lesson(lesson)
                submission.submitted_at = timezone.now()
                submission.review_started_at = None
                submission.reviewed_at = None
                submission.canceled_at = None
                submission.reviewer_comment = ""
                submission.save()
                if submission.reviewer:
                    messages.success(request, f"Работа отправлена ревьюеру {submission.reviewer.get_full_name() or submission.reviewer.username}.")
                else:
                    messages.warning(request, "Работа отправлена, но на курс пока не назначен ревьюер. Администратор увидит её в общей очереди.")
            return redirect("homework-workspace", pk=lesson.id)

        if action == "cancel":
            if submission.can_cancel:
                submission.status = HomeworkSubmission.STATUS_CANCELED
                submission.canceled_at = timezone.now()
                submission.save(update_fields=["status", "canceled_at", "updated_at"])
                messages.info(request, "Отправка отменена.")
            else:
                messages.error(request, "Отменить нельзя: ревьюер уже начал проверку.")
            return redirect("homework-workspace", pk=lesson.id)

        if action == "chat":
            text = (request.POST.get("chat_text") or "").strip()
            if text:
                HomeworkChatMessage.objects.create(submission=submission, sender=request.user, text=text)
            return redirect(f"{request.path}?tab=chat")

    tab = request.GET.get("tab") or "assignment"
    progress = _status_progress(submission.status)
    progress_map = {status: idx for idx, (status, _) in enumerate(progress)}
    current_index = progress_map.get(submission.status, 0)

    context = {
        "lesson": lesson,
        "submission": submission,
        "chat_messages": submission.messages.select_related("sender"),
        "tab": tab,
        "progress": progress,
        "current_index": current_index,
    }
    return render(request, "learning/homework_workspace.html", context)


@login_required
def reviewer_queue(request):
    if not _is_reviewer(request.user):
        return HttpResponseForbidden("Reviewer access required")

    queue = (
        HomeworkSubmission.objects.select_related("lesson__module__course", "student", "reviewer")
        .filter(status__in=[
            HomeworkSubmission.STATUS_SUBMITTED,
            HomeworkSubmission.STATUS_IN_REVIEW,
        ])
        .order_by("submitted_at", "id")
    )
    assigned_courses = None
    if not request.user.is_staff:
        queue = queue.filter(reviewer=request.user)
        assigned_courses = CourseReviewerAssignment.objects.select_related("course").filter(reviewer=request.user)

    return render(
        request,
        "learning/reviewer_queue.html",
        {
            "queue": queue,
            "assigned_courses": assigned_courses,
        },
    )


@login_required
def reviewer_submission_detail(request, submission_id):
    if not _is_reviewer(request.user):
        return HttpResponseForbidden("Reviewer access required")

    submission = get_object_or_404(
        HomeworkSubmission.objects.select_related("lesson__module__course", "student", "reviewer"),
        pk=submission_id,
    )
    if not _reviewer_can_access_submission(request.user, submission):
        return HttpResponseForbidden("Submission is assigned to another reviewer")

    if submission.status == HomeworkSubmission.STATUS_SUBMITTED and not submission.review_started_at:
        submission.status = HomeworkSubmission.STATUS_IN_REVIEW
        submission.review_started_at = timezone.now()
        update_fields = ["status", "review_started_at", "updated_at"]
        if not submission.reviewer_id:
            submission.reviewer = request.user
            update_fields.append("reviewer")
        submission.save(update_fields=update_fields)

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "approve":
            submission.status = HomeworkSubmission.STATUS_APPROVED
            submission.reviewed_at = timezone.now()
            if not submission.reviewer_id:
                submission.reviewer = request.user
            submission.reviewer_comment = (request.POST.get("reviewer_comment") or "").strip()
            submission.save()
            LessonProgress.objects.get_or_create(user=submission.student, lesson=submission.lesson)
            messages.success(request, "Домашка принята.")
            return redirect("reviewer-submission", submission_id=submission.id)

        if action == "request_changes":
            submission.status = HomeworkSubmission.STATUS_CHANGES
            submission.reviewed_at = timezone.now()
            if not submission.reviewer_id:
                submission.reviewer = request.user
            submission.reviewer_comment = (request.POST.get("reviewer_comment") or "").strip()
            submission.save()
            messages.info(request, "Отправлены правки студенту.")
            return redirect("reviewer-submission", submission_id=submission.id)

        if action == "chat":
            text = (request.POST.get("chat_text") or "").strip()
            if text:
                HomeworkChatMessage.objects.create(submission=submission, sender=request.user, text=text)
            return redirect(f"{request.path}?tab=chat")

    tab = request.GET.get("tab") or "review"
    context = {
        "submission": submission,
        "lesson": submission.lesson,
        "tab": tab,
        "chat_messages": submission.messages.select_related("sender"),
    }
    return render(request, "learning/reviewer_submission_detail.html", context)
