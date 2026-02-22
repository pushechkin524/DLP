from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.db import models
from django.db.models import Count, Sum
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render, get_object_or_404
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse
import re
from datetime import datetime

from .forms import CourseForm, LessonForm, ModuleForm, LessonAttachmentForm, CourseSalePageForm, CourseLaunchForm
from .models import (
    Course,
    CourseLaunch,
    CuratorGroup,
    CuratorGroupMember,
    CuratorGroupMessage,
    CuratorGroupMessageRead,
    Enrollment,
    Lesson,
    LessonAttachment,
    LessonProgress,
    Module,
    Profile,
)


def _next_after_login(user):
    """Return landing route name depending on privileges."""
    return "admin-courses" if user.is_staff else "dashboard"


def home(request):
    if request.method == "POST":
        action = request.POST.get("action")
        next_url = request.POST.get("next")

        if action == "login":
            identifier = (request.POST.get("email") or "").strip()
            password = request.POST.get("password", "")
            # Пытаемся аутентифицировать по логину или по email
            user = authenticate(request, username=identifier, password=password)
            if not user:
                # если несколько пользователей с одним email — пробуем первый
                by_email = User.objects.filter(email__iexact=identifier).order_by("id").first()
                if by_email:
                    user = authenticate(request, username=by_email.username, password=password)
                else:
                    user = None

            if user:
                auth_login(request, user)
                messages.success(request, "Вы вошли в систему.")
                if next_url and url_has_allowed_host_and_scheme(
                    next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
                ):
                    return redirect(next_url)
                return redirect(_next_after_login(user))
            messages.error(request, "Неверный email или пароль.")

        elif action == "signup":
            name = request.POST.get("name", "").strip()
            email = request.POST.get("email", "").strip().lower()
            phone = request.POST.get("phone", "").strip()
            password = request.POST.get("password", "")

            if not all([name, email, phone, password]):
                messages.error(request, "Заполните все поля, включая телефон.")
            elif User.objects.filter(username=email).exists():
                messages.error(request, "Такой email уже зарегистрирован.")
            else:
                first_name, *last = name.split(" ", 1)
                last_name = last[0] if last else ""
                user = User.objects.create_user(
                    username=email,
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                )
                profile, _ = Profile.objects.get_or_create(user=user)
                profile.phone = phone
                profile.save(update_fields=["phone"])
                auth_login(request, user)
                messages.success(request, "Аккаунт создан. Добро пожаловать!")
                if next_url and url_has_allowed_host_and_scheme(
                    next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
                ):
                    return redirect(next_url)
                return redirect(_next_after_login(user))

    featured_courses = Course.objects.filter(status="open").order_by("title")[:2]
    return render(request, "courses/home.html", {"featured_courses": featured_courses})


def course_sale_page(request, slug):
    course = get_object_or_404(Course, slug=slug)
    if course.status == "archived":
        return redirect("home")
    today = datetime.utcnow().date()
    launches = course.launches.filter(is_active=True, starts_at__gte=today).order_by("starts_at")
    if not launches.exists():
        launches = course.launches.filter(is_active=True).order_by("starts_at")
    return render(request, "courses/course_sale_page.html", {"course": course, "launches": launches})


@login_required
def logout_view(request):
    auth_logout(request)
    messages.info(request, "Вы вышли из аккаунта.")
    return redirect("home")


@login_required
def dashboard(request):
    if not Course.objects.exists():
        seed_demo_courses()
    profile, _ = Profile.objects.get_or_create(user=request.user)
    all_courses = Course.objects.exclude(status="archived").prefetch_related("modules")
    my_courses = Course.objects.filter(enrollments__user=request.user).exclude(status="archived").prefetch_related("modules")
    my_course_ids = list(my_courses.values_list("id", flat=True))
    active_tab = request.GET.get("tab", "all")
    if active_tab not in {"all", "my"}:
        active_tab = "all"
    return render(
        request,
        "courses/dashboard.html",
        {
            "courses": all_courses,
            "my_courses": my_courses,
            "my_course_ids": my_course_ids,
            "active_tab": active_tab,
            "profile": profile,
            "is_reviewer": request.user.groups.filter(name="reviewer").exists(),
            "is_curator": request.user.groups.filter(name="curator").exists(),
        },
    )


@login_required
def profile(request):
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    if request.method == "POST":
        avatar = request.FILES.get("avatar")
        phone = request.POST.get("phone", "").strip()
        telegram_url = request.POST.get("telegram_url", "").strip()
        if avatar:
            profile.avatar = avatar
        profile.phone = phone
        profile.telegram_url = telegram_url
        profile.save()
        messages.success(request, "Профиль обновлён.")
        return redirect("profile")

    full_name = (user.get_full_name() or user.username).strip()
    initials = "".join([part[0] for part in full_name.split()[:2]]).upper() or "D"
    my_courses = Course.objects.filter(enrollments__user=user).exclude(status="archived")
    all_courses = Course.objects.exclude(status="archived")

    context = {
        "full_name": full_name,
        "email": user.email,
        "initials": initials,
        "username": user.username,
        "profile": profile,
        "my_courses": my_courses,
        "all_courses": all_courses,
    }
    return render(request, "courses/profile.html", context)


@login_required
def course_detail(request, slug):
    course = get_object_or_404(Course.objects.prefetch_related("modules__lessons"), slug=slug)
    if course.status == "archived" and not request.user.is_staff:
        messages.error(request, "Курс находится в архиве и недоступен.")
        return redirect("dashboard")
    enrollment = Enrollment.objects.select_related("selected_launch").filter(user=request.user, course=course).first()
    is_owned = bool(enrollment)
    today = datetime.utcnow().date()
    is_launch_locked = (
        bool(enrollment and enrollment.selected_launch and enrollment.selected_launch.starts_at > today)
        and not request.user.is_staff
    )

    # Homework review status badges for current user in course program list.
    from learning.models import HomeworkSubmission

    submissions = HomeworkSubmission.objects.filter(
        student=request.user,
        lesson__module__course=course,
    ).only("lesson_id", "status")
    status_by_lesson_id = {item.lesson_id: item.status for item in submissions}

    for module in course.modules.all():
        for lesson in module.lessons.all():
            lesson.is_locked = is_launch_locked
            lesson.homework_badge = None
            if lesson.lesson_type != "homework":
                continue

            status = status_by_lesson_id.get(lesson.id)
            if status in {"submitted", "in_review"}:
                lesson.homework_badge = {"text": "На проверке", "color": "#8cf0ff", "icon": "fa-regular fa-clock"}
            elif status == "approved":
                lesson.homework_badge = {"text": "Принято", "color": "#6cffb4", "icon": "fa-regular fa-circle-check"}
            elif status in {"changes_requested", "canceled"}:
                lesson.homework_badge = {"text": "Не принято", "color": "#ff7d8b", "icon": "fa-regular fa-circle-xmark"}

    group_chat = _student_group_for_course(request.user, course) if not request.user.is_staff else None

    return render(
        request,
        "courses/course_detail.html",
        {
            "course": course,
            "is_owned": is_owned,
            "is_launch_locked": is_launch_locked,
            "selected_launch": enrollment.selected_launch if enrollment else None,
            "has_group_chat": bool(group_chat),
            "chat_unread_count": _group_unread_count_for_user(group_chat, request.user) if group_chat else 0,
        },
    )


@login_required
def course_buy(request, slug):
    course = get_object_or_404(Course, slug=slug, status__in=["open", "coming_soon"])
    launches = course.launches.filter(is_active=True).order_by("starts_at")
    if request.method == "POST":
        launch_id = request.POST.get("launch_id")
        selected_launch = launches.filter(pk=launch_id).first() if launch_id else None
        if not selected_launch:
            messages.error(request, "Выберите дату запуска группы.")
            return render(request, "courses/course_purchase.html", {"course": course, "launches": launches})

        enrollment, created = Enrollment.objects.get_or_create(
            user=request.user, course=course, defaults={"price_paid": course.price}
        )
        enrollment.selected_launch = selected_launch
        if created:
            enrollment.price_paid = course.price
        enrollment.save(update_fields=["selected_launch", "price_paid"] if created else ["selected_launch"])
        messages.success(request, "Курс добавлен в ваши курсы.")
        return redirect("dashboard")
    return render(request, "courses/course_purchase.html", {"course": course, "launches": launches})


@login_required
def lesson_detail(request, pk):
    try:
        lesson = Lesson.objects.select_related("module__course").prefetch_related("attachments").get(pk=pk)
    except Lesson.DoesNotExist:
        messages.error(request, "Урок не найден.")
        return redirect("dashboard")

    enrollment = Enrollment.objects.select_related("selected_launch").filter(
        user=request.user,
        course=lesson.module.course,
    ).first()
    today = datetime.utcnow().date()
    if (
        enrollment
        and enrollment.selected_launch
        and enrollment.selected_launch.starts_at > today
        and not request.user.is_staff
    ):
        messages.info(
            request,
            f"Уроки откроются {enrollment.selected_launch.starts_at.strftime('%d.%m.%Y')}.",
        )
        return redirect("course-detail", slug=lesson.module.course.slug)

    LessonProgress.objects.get_or_create(user=request.user, lesson=lesson)

    if lesson.lesson_type == "homework":
        q = (request.GET.get("q") or "").strip()
        target = reverse("homework-workspace", kwargs={"pk": lesson.id})
        if q:
            target = f"{target}?q={q}"
        return redirect(target)

    return render(request, "courses/lesson_detail.html", {"lesson": lesson})


# --- Admin UI (custom, not Django admin) ---


def _require_staff(request):
    if not request.user.is_staff:
        messages.error(request, "Недостаточно прав. Нужен staff-доступ.")
        return False
    return True


def _require_superuser(request):
    if not request.user.is_superuser:
        messages.error(request, "Недостаточно прав. Нужен superuser-доступ.")
        return False
    return True


def _is_curator(user):
    return user.is_staff or user.groups.filter(name="curator").exists()


def _student_group_for_course(user, course):
    membership_qs = CuratorGroupMember.objects.select_related("group__launch").filter(
        student=user,
        group__course=course,
    )
    enrollment = Enrollment.objects.select_related("selected_launch").filter(user=user, course=course).first()
    if enrollment and enrollment.selected_launch_id:
        by_launch = membership_qs.filter(group__launch_id=enrollment.selected_launch_id).order_by("-group__created_at").first()
        if by_launch:
            return by_launch.group
    membership = membership_qs.order_by("-group__created_at").first()
    return membership.group if membership else None


def _group_unread_count_for_user(group, user):
    return (
        CuratorGroupMessage.objects.filter(group=group)
        .exclude(author=user)
        .exclude(reads__user=user)
        .count()
    )


@login_required
def admin_courses(request):
    if not _require_staff(request):
        return redirect("dashboard")

    if request.method == "POST":
        form = CourseForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Курс создан.")
            return redirect("admin-courses")
    else:
        form = CourseForm()

    courses = Course.objects.all().prefetch_related("modules__lessons")
    return render(request, "courses/admin_courses.html", {"courses": courses, "form": form})


@login_required
def admin_course_sale_page_edit(request, slug):
    if not _require_staff(request):
        return redirect("dashboard")

    course = get_object_or_404(Course, slug=slug)
    if request.method == "POST":
        form = CourseSalePageForm(request.POST, request.FILES, instance=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Sale page курса обновлена.")
            return redirect("admin-course-sale-page-edit", slug=course.slug)
    else:
        form = CourseSalePageForm(instance=course)

    return render(request, "courses/admin_course_sale_page.html", {"course": course, "form": form})


@login_required
def admin_users(request):
    if not _require_superuser(request):
        return redirect("dashboard")

    reviewer_group, _ = Group.objects.get_or_create(name="reviewer")
    curator_group, _ = Group.objects.get_or_create(name="curator")

    if request.method == "POST":
        user_id = request.POST.get("user_id")
        role = request.POST.get("role")
        target_user = get_object_or_404(User, pk=user_id)

        if target_user == request.user:
            messages.error(request, "Нельзя менять роль самому себе через этот экран.")
            return redirect("admin-users")

        if role == "student":
            target_user.is_staff = False
            target_user.is_superuser = False
            target_user.groups.remove(reviewer_group)
            target_user.groups.remove(curator_group)
        elif role == "admin":
            target_user.is_staff = True
            target_user.is_superuser = False
            target_user.groups.remove(reviewer_group)
            target_user.groups.remove(curator_group)
        elif role == "reviewer":
            target_user.is_staff = False
            target_user.is_superuser = False
            target_user.groups.add(reviewer_group)
            target_user.groups.remove(curator_group)
        elif role == "curator":
            target_user.is_staff = False
            target_user.is_superuser = False
            target_user.groups.remove(reviewer_group)
            target_user.groups.add(curator_group)
        else:
            messages.error(request, "Неизвестная роль.")
            return redirect("admin-users")

        target_user.save(update_fields=["is_staff", "is_superuser"])
        messages.success(request, f"Роль пользователя {target_user.username} обновлена.")
        return redirect("admin-users")

    users = User.objects.all().order_by("id")
    users_with_roles = []
    for user in users:
        if user.is_superuser:
            role = "superuser"
        elif user.groups.filter(name="curator").exists():
            role = "curator"
        elif user.groups.filter(name="reviewer").exists():
            role = "reviewer"
        elif user.is_staff:
            role = "admin"
        else:
            role = "student"
        users_with_roles.append({"user": user, "role": role})

    return render(request, "courses/admin_users.html", {"users_with_roles": users_with_roles})


@login_required
def admin_stats(request):
    if not _require_staff(request):
        return redirect("dashboard")

    date_from_raw = (request.GET.get("date_from") or "").strip()
    date_to_raw = (request.GET.get("date_to") or "").strip()
    export = request.GET.get("export") == "1"

    date_from = None
    date_to = None
    if date_from_raw:
        try:
            date_from = datetime.strptime(date_from_raw, "%Y-%m-%d").date()
        except ValueError:
            messages.error(request, "Неверный формат даты начала периода.")
            return redirect("admin-stats")
    if date_to_raw:
        try:
            date_to = datetime.strptime(date_to_raw, "%Y-%m-%d").date()
        except ValueError:
            messages.error(request, "Неверный формат даты окончания периода.")
            return redirect("admin-stats")

    sales_qs = Enrollment.objects.select_related("course", "user")
    if date_from:
        sales_qs = sales_qs.filter(created_at__date__gte=date_from)
    if date_to:
        sales_qs = sales_qs.filter(created_at__date__lte=date_to)

    sales_by_course = (
        sales_qs.values("course__title", "course__slug")
        .annotate(sales_count=Count("id"), revenue=Sum("price_paid"))
        .order_by("-revenue", "-sales_count", "course__title")
    )

    total_revenue = sales_qs.aggregate(total=Sum("price_paid"))["total"] or 0

    if export:
        try:
            from openpyxl import Workbook
        except Exception:
            messages.error(request, "Для экспорта в Excel нужен пакет openpyxl.")
            return redirect("admin-stats")

        workbook = Workbook()
        ws = workbook.active
        ws.title = "Sales"
        ws.append(["Период с", date_from_raw or "—", "по", date_to_raw or "—"])
        ws.append(["Продаж", sales_qs.count(), "Выручка", float(total_revenue)])
        ws.append([])
        ws.append(["Курс", "Slug", "Количество продаж", "Выручка"])
        for row in sales_by_course:
            ws.append(
                [
                    row["course__title"],
                    row["course__slug"],
                    row["sales_count"],
                    float(row["revenue"] or 0),
                ]
            )

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        filename = f"course_sales_{date_from_raw or 'all'}_{date_to_raw or 'all'}.xlsx"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        workbook.save(response)
        return response

    overview = {
        "courses_total": Course.objects.count(),
        "courses_open": Course.objects.filter(status="open").count(),
        "courses_archived": Course.objects.filter(status="archived").count(),
        "users_total": User.objects.count(),
        "students_total": User.objects.filter(is_staff=False, is_superuser=False).count(),
        "reviewers_total": User.objects.filter(groups__name="reviewer").distinct().count(),
        "enrollments_total": Enrollment.objects.count(),
        "sales_period_count": sales_qs.count(),
        "sales_period_revenue": total_revenue,
    }

    context = {
        "overview": overview,
        "sales_by_course": sales_by_course,
        "date_from": date_from_raw,
        "date_to": date_to_raw,
    }
    return render(request, "courses/admin_stats.html", context)


@login_required
def curator_groups(request):
    if not _is_curator(request.user):
        return HttpResponseForbidden("Curator access required")

    course_id = (request.GET.get("course_id") or "").strip()
    launch_id = (request.GET.get("launch_id") or "").strip()
    courses = Course.objects.exclude(status="archived").order_by("title")

    selected_course = courses.filter(pk=course_id).first() if course_id else None
    launches = (
        CourseLaunch.objects.filter(course=selected_course, is_active=True).order_by("starts_at")
        if selected_course
        else CourseLaunch.objects.none()
    )
    selected_launch = launches.filter(pk=launch_id).first() if launch_id else None

    eligible_enrollments = Enrollment.objects.none()
    if selected_course and selected_launch:
        eligible_enrollments = Enrollment.objects.select_related("user").filter(
            course=selected_course,
            selected_launch=selected_launch,
        )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            post_course_id = request.POST.get("course_id")
            post_launch_id = request.POST.get("launch_id")
            title = (request.POST.get("title") or "").strip()
            student_ids = request.POST.getlist("student_ids")

            course = get_object_or_404(Course, pk=post_course_id)
            launch = get_object_or_404(CourseLaunch, pk=post_launch_id, course=course)

            group = CuratorGroup.objects.create(
                curator=request.user,
                course=course,
                launch=launch,
                title=title or f"{course.title} · {launch.starts_at.strftime('%d.%m.%Y')}",
            )

            valid_student_ids = set(
                Enrollment.objects.filter(course=course, selected_launch=launch).values_list("user_id", flat=True)
            )
            create_rows = []
            for student_id in student_ids:
                try:
                    sid = int(student_id)
                except ValueError:
                    continue
                if sid in valid_student_ids:
                    create_rows.append(CuratorGroupMember(group=group, student_id=sid))
            if create_rows:
                CuratorGroupMember.objects.bulk_create(create_rows, ignore_conflicts=True)

            messages.success(request, "Группа куратора создана.")
            return redirect("curator-group-detail", group_id=group.id)

    groups_qs = CuratorGroup.objects.select_related("course", "launch", "curator")
    if not request.user.is_staff:
        groups_qs = groups_qs.filter(curator=request.user)
    groups = groups_qs.order_by("-created_at")

    context = {
        "courses": courses,
        "selected_course": selected_course,
        "launches": launches,
        "selected_launch": selected_launch,
        "eligible_enrollments": eligible_enrollments,
        "groups": groups,
    }
    return render(request, "courses/curator_groups.html", context)


@login_required
def curator_group_detail(request, group_id):
    group = get_object_or_404(CuratorGroup.objects.select_related("course", "launch", "curator"), pk=group_id)
    if not (request.user.is_staff or group.curator_id == request.user.id):
        return HttpResponseForbidden("Curator access required")

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_member":
            student_id = request.POST.get("student_id")
            if student_id:
                CuratorGroupMember.objects.get_or_create(group=group, student_id=student_id)
                messages.success(request, "Студент добавлен в группу.")
        elif action == "remove_member":
            member_id = request.POST.get("member_id")
            CuratorGroupMember.objects.filter(pk=member_id, group=group).delete()
            messages.info(request, "Студент удалён из группы.")
        elif action == "post_message":
            text = (request.POST.get("message_text") or "").strip()
            if text:
                CuratorGroupMessage.objects.create(group=group, author=request.user, text=text)
                messages.success(request, "Сообщение отправлено в инфо-чат группы.")
        return redirect("curator-group-detail", group_id=group.id)

    members = group.memberships.select_related("student")
    existing_student_ids = members.values_list("student_id", flat=True)
    candidates = Enrollment.objects.select_related("user").filter(
        course=group.course,
        selected_launch=group.launch,
    ).exclude(user_id__in=existing_student_ids)
    group_messages = group.messages.select_related("author").order_by("-created_at")[:50]

    return render(
        request,
        "courses/curator_group_detail.html",
        {
            "group": group,
            "members": members,
            "candidates": candidates,
            "group_messages": group_messages,
        },
    )


@login_required
def curator_student_progress(request, group_id, student_id):
    group = get_object_or_404(CuratorGroup.objects.select_related("course", "launch", "curator"), pk=group_id)
    if not (request.user.is_staff or group.curator_id == request.user.id):
        return HttpResponseForbidden("Curator access required")

    member = get_object_or_404(CuratorGroupMember.objects.select_related("student"), group=group, student_id=student_id)
    student = member.student
    course = group.course
    modules = course.modules.all().prefetch_related("lessons")

    progress_ids = set(
        LessonProgress.objects.filter(user=student, lesson__module__course=course).values_list("lesson_id", flat=True)
    )

    total_lessons = 0
    completed_lessons = 0
    current_lesson = None
    current_module = None

    for module in modules:
        for lesson in module.lessons.all():
            total_lessons += 1
            lesson.is_completed = lesson.id in progress_ids
            if lesson.is_completed:
                completed_lessons += 1
            elif not current_lesson:
                current_lesson = lesson
                current_module = module

    context = {
        "group": group,
        "student": student,
        "course": course,
        "modules": modules,
        "total_lessons": total_lessons,
        "completed_lessons": completed_lessons,
        "current_lesson": current_lesson,
        "current_module": current_module,
    }
    return render(request, "courses/curator_student_progress.html", context)


@login_required
def curator_student_profile(request, group_id, student_id):
    group = get_object_or_404(CuratorGroup.objects.select_related("course", "launch", "curator"), pk=group_id)
    if not (request.user.is_staff or group.curator_id == request.user.id):
        return HttpResponseForbidden("Curator access required")

    member = get_object_or_404(CuratorGroupMember.objects.select_related("student"), group=group, student_id=student_id)
    student = member.student
    student_profile, _ = Profile.objects.get_or_create(user=student)

    enrollment = Enrollment.objects.select_related("selected_launch").filter(
        user=student,
        course=group.course,
    ).first()

    return render(
        request,
        "courses/curator_student_profile.html",
        {
            "group": group,
            "student": student,
            "student_profile": student_profile,
            "enrollment": enrollment,
        },
    )


@login_required
def admin_course_edit(request, slug):
    if not _require_staff(request):
        return redirect("dashboard")

    course = Course.objects.prefetch_related("modules__lessons").get(slug=slug)
    if request.method == "POST":
        form = CourseForm(request.POST, request.FILES, instance=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Курс обновлён.")
            return redirect("admin-course-edit", slug=course.slug)
    else:
        form = CourseForm(instance=course)

    modules = course.modules.all().prefetch_related("lessons")
    launches = course.launches.all()
    module_form = ModuleForm()
    launch_form = CourseLaunchForm()
    return render(
        request,
        "courses/admin_course_edit.html",
        {
            "course": course,
            "form": form,
            "modules": modules,
            "module_form": module_form,
            "launches": launches,
            "launch_form": launch_form,
        },
    )


@login_required
def admin_course_launch_create(request, slug):
    if not _require_staff(request):
        return redirect("dashboard")

    course = get_object_or_404(Course, slug=slug)
    if request.method == "POST":
        form = CourseLaunchForm(request.POST)
        if form.is_valid():
            launch = form.save(commit=False)
            launch.course = course
            launch.save()
            messages.success(request, "Запуск добавлен.")
        else:
            messages.error(request, "Не удалось добавить запуск. Проверьте дату.")
    return redirect("admin-course-edit", slug=course.slug)


@login_required
def admin_course_launch_update(request, launch_id):
    if not _require_staff(request):
        return redirect("dashboard")

    launch = get_object_or_404(CourseLaunch.objects.select_related("course"), pk=launch_id)
    if request.method == "POST":
        form = CourseLaunchForm(request.POST, instance=launch)
        if form.is_valid():
            form.save()
            messages.success(request, "Запуск обновлён.")
        else:
            messages.error(request, "Не удалось обновить запуск.")
    return redirect("admin-course-edit", slug=launch.course.slug)


@login_required
def admin_course_launch_delete(request, launch_id):
    if not _require_staff(request):
        return redirect("dashboard")

    launch = get_object_or_404(CourseLaunch.objects.select_related("course"), pk=launch_id)
    course_slug = launch.course.slug
    if request.method == "POST":
        launch.delete()
        messages.info(request, "Запуск удалён.")
    return redirect("admin-course-edit", slug=course_slug)


@login_required
def admin_module_create(request, slug):
    if not _require_staff(request):
        return redirect("dashboard")

    course = Course.objects.get(slug=slug)
    if request.method == "POST":
        form = ModuleForm(request.POST)
        if form.is_valid():
            module = form.save(commit=False)
            module.course = course
            module.save()
            messages.success(request, "Модуль добавлен.")
        else:
            messages.error(request, "Исправьте ошибки в форме модуля.")
    return redirect("admin-course-edit", slug=course.slug)


@login_required
def admin_lesson_edit(request, pk):
    if not _require_staff(request):
        return redirect("dashboard")

    lesson = Lesson.objects.select_related("module__course").get(pk=pk)
    if request.method == "POST":
        form = LessonForm(request.POST, instance=lesson)
        if form.is_valid():
            form.save()
            messages.success(request, "Урок сохранён.")
            return redirect("admin-lesson-edit", pk=lesson.id)
    else:
        form = LessonForm(instance=lesson)

    attach_form = LessonAttachmentForm()
    attachments = lesson.attachments.all()
    return render(
        request,
        "courses/admin_lesson_edit.html",
        {"lesson": lesson, "form": form, "attach_form": attach_form, "attachments": attachments},
    )


@login_required
def admin_lesson_create(request, module_id):
    if not _require_staff(request):
        return redirect("dashboard")

    module = Module.objects.select_related("course").get(pk=module_id)
    if request.method == "POST":
        form = LessonForm(request.POST)
        if form.is_valid():
            lesson = form.save(commit=False)
            lesson.module = module
            lesson.save()
            messages.success(request, "Урок создан.")
        else:
            messages.error(request, "Исправьте ошибки в форме урока.")
    return redirect("admin-course-edit", slug=module.course.slug)


@login_required
def admin_lesson_attachment_upload(request, pk):
    if not _require_staff(request):
        return redirect("dashboard")

    lesson = Lesson.objects.select_related("module__course").get(pk=pk)
    if request.method == "POST":
        form = LessonAttachmentForm(request.POST, request.FILES)
        if form.is_valid():
            att = form.save(commit=False)
            att.lesson = lesson
            if not att.title:
                att.title = att.file.name
            att.save()
            messages.success(request, "Файл загружен. Скопируйте ссылку и вставьте в Markdown.")
        else:
            messages.error(request, "Не удалось загрузить файл. Проверьте формат.")
    return redirect("admin-lesson-edit", pk=lesson.id)


# --- API helpers & views ---

def get_courses_data():
    # Try DB, if empty — seed demo data
    if not Course.objects.exists():
        seed_demo_courses()
    qs = Course.objects.all().prefetch_related("modules__lessons")
    data = []
    for course in qs:
        modules = course.modules.all()
        data.append(
            {
                "id": course.id,
                "slug": course.slug,
                "title": course.title,
                "price": course.price,
                "level": course.get_level_display(),
                "duration": f"{course.duration_weeks} недель",
                "modules": modules.count(),
                "students": course.enrollments.count() if hasattr(course, "enrollments") else 0,
                "status": course.status,
            }
        )
    return data


@login_required
def api_courses_list(request):
    data = serialize_courses()
    return JsonResponse({"count": len(data), "results": data})


@login_required
def api_course_detail(request, slug: str):
    try:
        course = Course.objects.prefetch_related("modules__lessons").get(slug=slug)
    except Course.DoesNotExist:
        return JsonResponse({"detail": "Not found"}, status=404)
    return JsonResponse(serialize_course(course))


@login_required
def api_lesson_detail(request, pk: int):
    try:
        lesson = Lesson.objects.select_related("module__course").get(pk=pk)
    except Lesson.DoesNotExist:
        return JsonResponse({"detail": "Not found"}, status=404)
    data = {
        "id": lesson.id,
        "title": lesson.title,
        "content": lesson.content,
        "lesson_type": lesson.lesson_type,
        "module": {
            "id": lesson.module.id,
            "title": lesson.module.title,
            "course_slug": lesson.module.course.slug,
        },
    }
    return JsonResponse(data)


@login_required
def api_profile(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        phone = request.POST.get("phone", "").strip()
        telegram_url = request.POST.get("telegram_url", "").strip()
        avatar = request.FILES.get("avatar")
        if phone:
            profile.phone = phone
        profile.telegram_url = telegram_url
        if avatar:
            profile.avatar = avatar
        profile.save()

    avatar_url = request.build_absolute_uri(profile.avatar.url) if profile.avatar else None
    data = {
        "full_name": (request.user.get_full_name() or request.user.username).strip(),
        "email": request.user.email,
        "phone": profile.phone,
        "telegram_url": profile.telegram_url,
        "avatar_url": avatar_url,
        "username": request.user.username,
    }
    return JsonResponse(data)


def _can_access_lesson(user, lesson):
    if user.is_staff or user.is_superuser:
        return True
    return Enrollment.objects.filter(user=user, course=lesson.module.course).exists()


def _can_access_course(user, course):
    if user.is_staff or user.is_superuser:
        return True
    return Enrollment.objects.filter(user=user, course=course).exists()


@login_required
def api_group_chat(request):
    course_id = request.GET.get("course_id")
    lesson_id = request.GET.get("lesson_id")
    course = None
    if course_id:
        course = get_object_or_404(Course, pk=course_id)
        if not _can_access_course(request.user, course):
            return JsonResponse({"detail": "Forbidden"}, status=403)
    elif lesson_id:
        lesson = get_object_or_404(Lesson.objects.select_related("module__course"), pk=lesson_id)
        if not _can_access_lesson(request.user, lesson):
            return JsonResponse({"detail": "Forbidden"}, status=403)
        course = lesson.module.course
    else:
        return JsonResponse({"detail": "course_id or lesson_id is required"}, status=400)

    group = _student_group_for_course(request.user, course)
    if not group:
        return JsonResponse({"count": 0, "unread_count": 0, "group_title": "", "results": []})

    messages_qs = group.messages.select_related("author").order_by("-created_at")[:80]
    results = [
        {
            "id": msg.id,
            "author": msg.author.get_full_name() or msg.author.username,
            "text": msg.text,
            "created_at": msg.created_at.strftime("%d.%m.%Y %H:%M"),
        }
        for msg in messages_qs
    ]
    unread_count = _group_unread_count_for_user(group, request.user)
    return JsonResponse(
        {
            "count": len(results),
            "unread_count": unread_count,
            "group_title": group.title,
            "results": results,
        }
    )


@login_required
def api_group_chat_mark_read(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)

    course_id = request.POST.get("course_id")
    lesson_id = request.POST.get("lesson_id")
    course = None
    if course_id:
        course = get_object_or_404(Course, pk=course_id)
        if not _can_access_course(request.user, course):
            return JsonResponse({"detail": "Forbidden"}, status=403)
    elif lesson_id:
        lesson = get_object_or_404(Lesson.objects.select_related("module__course"), pk=lesson_id)
        if not _can_access_lesson(request.user, lesson):
            return JsonResponse({"detail": "Forbidden"}, status=403)
        course = lesson.module.course
    else:
        return JsonResponse({"detail": "course_id or lesson_id is required"}, status=400)

    group = _student_group_for_course(request.user, course)
    if not group:
        return JsonResponse({"ok": True, "marked": 0})

    unread_messages = (
        CuratorGroupMessage.objects.filter(group=group)
        .exclude(author=request.user)
        .exclude(reads__user=request.user)
    )
    rows = [CuratorGroupMessageRead(message=msg, user=request.user) for msg in unread_messages]
    if rows:
        CuratorGroupMessageRead.objects.bulk_create(rows, ignore_conflicts=True)

    return JsonResponse({"ok": True, "marked": len(rows)})


@login_required
def api_notes(request):
    from learning.models import LessonNote

    if request.method == "GET":
        lesson_id = request.GET.get("lesson_id")
        notes_qs = LessonNote.objects.filter(user=request.user).select_related("lesson__module__course")
        if lesson_id:
            notes_qs = notes_qs.filter(lesson_id=lesson_id)

        results = [
            {
                "id": note.id,
                "lesson_id": note.lesson_id,
                "lesson_title": note.lesson.title,
                "course_title": note.lesson.module.course.title,
                "text": note.text,
                "context": note.context,
                "created_at": note.created_at.isoformat(),
            }
            for note in notes_qs[:100]
        ]
        return JsonResponse({"count": len(results), "results": results})

    if request.method == "POST":
        lesson_id = request.POST.get("lesson_id")
        text = (request.POST.get("text") or "").strip()
        context = (request.POST.get("context") or "").strip()
        if not lesson_id or not text:
            return JsonResponse({"detail": "lesson_id and text are required"}, status=400)

        lesson = get_object_or_404(Lesson.objects.select_related("module__course"), pk=lesson_id)
        if not _can_access_lesson(request.user, lesson):
            return JsonResponse({"detail": "Forbidden"}, status=403)

        note = LessonNote.objects.create(user=request.user, lesson=lesson, text=text, context=context)
        return JsonResponse(
            {
                "id": note.id,
                "lesson_id": note.lesson_id,
                "text": note.text,
                "context": note.context,
                "created_at": note.created_at.isoformat(),
            },
            status=201,
        )

    return JsonResponse({"detail": "Method not allowed"}, status=405)


@login_required
def api_note_delete(request, note_id):
    from learning.models import LessonNote

    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)

    note = get_object_or_404(LessonNote, pk=note_id, user=request.user)
    note.delete()
    return JsonResponse({"ok": True})


def api_schema(request):
    """Minimal OpenAPI 3.0 schema generated manually (no external libs)."""
    base_url = request.build_absolute_uri("/").rstrip("/")
    schema = {
        "openapi": "3.0.3",
        "info": {
            "title": "DLP API",
            "version": "0.1.0",
            "description": "API для курсов DLP. Временно без БД, данные заглушки.",
        },
        "servers": [{"url": base_url}],
        "paths": {
            "/api/courses/": {
                "get": {
                    "summary": "Список курсов",
                    "security": [{"cookieAuth": []}],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "count": {"type": "integer"},
                                            "results": {
                                                "type": "array",
                                                "items": {"$ref": "#/components/schemas/Course"},
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/api/courses/{slug}/": {
                "get": {
                    "summary": "Курс по slug",
                    "parameters": [
                        {
                            "name": "slug",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "security": [{"cookieAuth": []}],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Course"}
                                }
                            },
                        },
                        "404": {"description": "Not found"},
                    },
                }
            },
            "/api/profile/": {
                "get": {
                    "summary": "Текущий профиль",
                    "security": [{"cookieAuth": []}],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Profile"}
                                }
                            },
                        }
                    },
                },
                "post": {
                    "summary": "Обновить профиль (телефон/аватар)",
                    "security": [{"cookieAuth": []}],
                    "requestBody": {
                        "content": {
                            "multipart/form-data": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "phone": {"type": "string"},
                                        "telegram_url": {"type": "string", "format": "uri"},
                                        "avatar": {"type": "string", "format": "binary"},
                                    },
                                }
                            }
                        }
                    },
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Profile"}
                                }
                            },
                        }
                    },
                },
            },
            "/api/lessons/{id}/": {
                "get": {
                    "summary": "Урок по id",
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer"},
                        }
                    ],
                    "security": [{"cookieAuth": []}],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Lesson"}
                                }
                            },
                        },
                        "404": {"description": "Not found"},
                    },
                }
            },
        },
        "components": {
            "securitySchemes": {
                "cookieAuth": {"type": "apiKey", "in": "cookie", "name": "sessionid"}
            },
            "schemas": {
                "Course": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "slug": {"type": "string"},
                        "title": {"type": "string"},
                        "description": {"type": "string"},
                        "price": {"type": "number", "format": "decimal"},
                        "level": {
                            "type": "string",
                            "enum": ["beginner", "middle", "advanced"],
                        },
                        "duration_weeks": {"type": "integer"},
                        "status": {
                            "type": "string",
                            "enum": ["open", "coming_soon", "archived"],
                        },
                        "modules": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/Module"},
                        },
                    },
                    "required": ["id", "slug", "title", "price"],
                },
                "Module": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "title": {"type": "string"},
                        "order": {"type": "integer"},
                        "description": {"type": "string"},
                        "lessons": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/LessonSummary"},
                        },
                    },
                },
                "Profile": {
                    "type": "object",
                    "properties": {
                        "full_name": {"type": "string"},
                        "email": {"type": "string"},
                        "phone": {"type": "string"},
                        "telegram_url": {"type": "string", "format": "uri"},
                        "avatar_url": {"type": "string", "format": "uri", "nullable": True},
                        "username": {"type": "string"},
                    },
                },
                "Lesson": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "title": {"type": "string"},
                        "content": {"type": "string"},
                        "lesson_type": {"type": "string"},
                        "module": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "integer"},
                                "title": {"type": "string"},
                                "course_slug": {"type": "string"},
                            },
                        },
                    },
                },
                "LessonSummary": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "title": {"type": "string"},
                        "lesson_type": {"type": "string"},
                        "order": {"type": "integer"},
                    },
                },
            },
        },
    }
    return JsonResponse(schema)


@login_required
def api_lessons_search(request):
    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"count": 0, "results": []})

    course_ids = Enrollment.objects.filter(user=request.user).values_list("course_id", flat=True)
    lessons = (
        Lesson.objects.select_related("module__course")
        .filter(module__course_id__in=course_ids)
        .exclude(module__course__status="archived")
        .filter(models.Q(title__icontains=query) | models.Q(content__icontains=query))
        .order_by("module__course__title", "module__order", "order", "id")[:50]
    )

    def _plain_text(md: str):
        text = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", md or "")
        text = re.sub(r"\[[^\]]+\]\([^)]+\)", " ", text)
        text = re.sub(r"[`#>*_~\-]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    results = []
    low = query.lower()
    for lesson in lessons:
        body = _plain_text(lesson.content)
        idx = body.lower().find(low)
        if idx == -1:
            idx = 0
        start = max(0, idx - 70)
        end = min(len(body), idx + len(query) + 90)
        snippet = body[start:end]
        if start > 0:
            snippet = "..." + snippet
        if end < len(body):
            snippet = snippet + "..."

        lesson_url = reverse("lesson-detail", kwargs={"pk": lesson.id})
        results.append(
            {
                "lesson_id": lesson.id,
                "lesson_title": lesson.title,
                "lesson_type": lesson.get_lesson_type_display(),
                "course_title": lesson.module.course.title,
                "course_slug": lesson.module.course.slug,
                "module_title": lesson.module.title,
                "snippet": snippet,
                "url": f"{lesson_url}?q={query}",
            }
        )

    return JsonResponse({"count": len(results), "results": results})


def swagger_ui(request):
    """Lightweight Swagger UI using CDN."""
    schema_url = request.build_absolute_uri("/api/schema/")
    html = f"""
    <!doctype html>
    <html>
      <head>
        <title>DLP API · Swagger</title>
        <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css" />
      </head>
      <body>
        <div id="swagger"></div>
        <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
        <script>
          window.onload = () => {{
            SwaggerUIBundle({{ url: "{schema_url}", dom_id: '#swagger' }});
          }};
        </script>
      </body>
    </html>
    """
    return HttpResponse(html)


# --- serialization / seed helpers ---


def serialize_course(course: Course):
    modules = []
    for m in course.modules.all().prefetch_related("lessons"):
        modules.append(
            {
                "id": m.id,
                "title": m.title,
                "order": m.order,
                "description": m.description,
                "lessons": [
                    {
                        "id": l.id,
                        "title": l.title,
                        "lesson_type": l.lesson_type,
                        "order": l.order,
                    }
                    for l in m.lessons.all()
                ],
            }
        )

    return {
        "id": course.id,
        "slug": course.slug,
        "title": course.title,
        "description": course.description,
        "price": course.price,
        "level": course.level,
        "duration_weeks": course.duration_weeks,
        "status": course.status,
        "modules": modules,
    }


def serialize_courses():
    qs = Course.objects.all().prefetch_related("modules__lessons")
    return [serialize_course(c) for c in qs]


def seed_demo_courses():
    if Course.objects.exists():
        return

    # Курс 1
    course = Course.objects.create(
        title="Deep Learning Platform: базовый курс",
        slug="dlp-base",
        description="Вводный курс по DL: тензоры, полносвязные сети, оптимизация.",
        price=5900,
        level="beginner",
        duration_weeks=6,
        status="open",
    )
    m1 = Module.objects.create(course=course, title="Введение", order=1)
    m2 = Module.objects.create(course=course, title="Обучение сетей", order=2)
    Lesson.objects.create(
        module=m1,
        title="Что такое тензоры",
        content="Текст урока о тензорах, базовые операции.",
        order=1,
    )
    Lesson.objects.create(
        module=m1,
        title="Градиентный спуск",
        content="Градиент, шаг обучения, сходимость.",
        order=2,
        lesson_type="lecture",
    )
    Lesson.objects.create(
        module=m2,
        title="Полносвязные сети",
        content="Архитектура MLP, функции активации, обратное распространение.",
        order=1,
    )
    Lesson.objects.create(
        module=m2,
        title="Домашнее задание 1",
        content="Реализуйте обратное распространение для двухслойной сети.",
        order=2,
        lesson_type="homework",
    )

    # Курс 2
    course2 = Course.objects.create(
        title="LLM Практикум",
        slug="llm-practicum",
        description="Практика работы с современными LLM: промптинг, тонкая настройка, пайплайны.",
        price=8900,
        level="middle",
        duration_weeks=8,
        status="open",
    )
    Module.objects.create(course=course2, title="Промпт-инжиниринг", order=1)
    Module.objects.create(course=course2, title="Файнтюнинг", order=2)

    # Курс 3
    Course.objects.create(
        title="Data Engineering для ML",
        slug="data-eng-ml",
        description="Построение пайплайнов данных, оркестрация, мониторинг качества.",
        price=7400,
        level="middle",
        duration_weeks=7,
        status="open",
    )

    today = datetime.utcnow().date()
    CourseLaunch.objects.create(course=course, title="Ближайший запуск", starts_at=today)
    CourseLaunch.objects.create(course=course2, title="Следующий поток", starts_at=today)
