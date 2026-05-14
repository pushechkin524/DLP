from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.db.models import Count, Sum, Value, DecimalField, Q, Max
from django.db.models.functions import Coalesce
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render, get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse
import json
import os
import re
import uuid
from io import BytesIO
from datetime import datetime

from .forms import CourseForm, LessonForm, ModuleForm, LessonAttachmentForm, CourseSalePageForm, CourseLaunchForm
from .models import (
    Course,
    CoursePayment,
    CourseReviewerAssignment,
    CourseLaunch,
    CuratorDirectMessage,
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
    SupportMessage,
    SupportTicket,
)


def _next_after_login(user):
    """Return landing route name depending on privileges."""
    if user.is_staff:
        return "admin-courses"
    if user.groups.filter(name="reviewer").exists():
        return "reviewer-queue"
    return "dashboard"


def _is_valid_ru_phone(phone):
    digits = re.sub(r"\D", "", phone or "")
    return bool(re.fullmatch(r"\+7[\d\s().-]{10,20}", phone or "")) and len(digits) == 11 and digits.startswith("7")


def _password_policy_error(password):
    if len(password or "") < 8:
        return "Пароль должен содержать минимум 8 символов."
    if not re.search(r"[A-ZА-ЯЁ]", password):
        return "Пароль должен содержать хотя бы одну заглавную букву."
    if not re.search(r"[^A-Za-zА-Яа-яЁё0-9]", password):
        return "Пароль должен содержать хотя бы один спецсимвол."
    return ""


def home(request):
    if request.method == "POST":
        action = request.POST.get("action")
        next_url = request.POST.get("next")

        if action == "support_message":
            if not request.session.session_key:
                request.session.create()

            support_name = (request.POST.get("support_name") or "").strip()
            support_email = (request.POST.get("support_email") or "").strip().lower()
            support_text = (request.POST.get("support_text") or "").strip()

            if not support_text:
                messages.error(request, "Напишите вопрос для поддержки.")
                return redirect("/#support")

            ticket_qs = SupportTicket.objects.filter(status__in=[SupportTicket.STATUS_OPEN, SupportTicket.STATUS_ANSWERED])
            if request.user.is_authenticated:
                ticket = ticket_qs.filter(user=request.user).order_by("-updated_at").first()
            else:
                ticket = ticket_qs.filter(session_key=request.session.session_key).order_by("-updated_at").first()

            if not ticket:
                ticket = SupportTicket.objects.create(
                    user=request.user if request.user.is_authenticated else None,
                    session_key=request.session.session_key,
                    name=support_name,
                    email=support_email,
                    subject="Вопрос с главной страницы",
                )
            else:
                update_fields = []
                if request.user.is_authenticated and not ticket.user_id:
                    ticket.user = request.user
                    update_fields.append("user")
                if support_name and not ticket.name:
                    ticket.name = support_name
                    update_fields.append("name")
                if support_email and not ticket.email:
                    ticket.email = support_email
                    update_fields.append("email")
                if ticket.status == SupportTicket.STATUS_ANSWERED:
                    ticket.status = SupportTicket.STATUS_OPEN
                    update_fields.append("status")
                if update_fields:
                    ticket.save(update_fields=update_fields + ["updated_at"])

            SupportMessage.objects.create(
                ticket=ticket,
                author=request.user if request.user.is_authenticated else None,
                text=support_text,
                is_staff_reply=False,
            )
            ticket.status = SupportTicket.STATUS_OPEN
            ticket.save(update_fields=["status", "updated_at"])
            messages.success(request, "Сообщение отправлено в поддержку.")
            return redirect("/#support")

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
            last_name = request.POST.get("last_name", "").strip()
            first_name = request.POST.get("first_name", "").strip()
            middle_name = request.POST.get("middle_name", "").strip()
            email = request.POST.get("email", "").strip().lower()
            phone = request.POST.get("phone", "").strip()
            password = request.POST.get("password", "")
            policy_accepted = request.POST.get("policy_accepted") == "on"
            password_error = _password_policy_error(password)

            if not all([last_name, first_name, middle_name, email, phone, password]):
                messages.error(request, "Заполните ФИО полностью, email, телефон и пароль.")
            elif password_error:
                messages.error(request, password_error)
            elif not _is_valid_ru_phone(phone):
                messages.error(request, "Введите телефон в формате +7 999 123-45-67.")
            elif not policy_accepted:
                messages.error(request, "Необходимо принять политику конфиденциальности и пользовательское соглашение.")
            elif User.objects.filter(username=email).exists():
                messages.error(request, "Такой email уже зарегистрирован.")
            else:
                user = User.objects.create_user(
                    username=email,
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                )
                profile, _ = Profile.objects.get_or_create(user=user)
                profile.phone = phone
                profile.middle_name = middle_name
                profile.save(update_fields=["phone", "middle_name"])
                auth_login(request, user)
                messages.success(request, "Аккаунт создан. Добро пожаловать!")
                if next_url and url_has_allowed_host_and_scheme(
                    next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
                ):
                    return redirect(next_url)
                return redirect(_next_after_login(user))

    support_ticket = None
    support_messages = []
    if request.session.session_key:
        support_qs = SupportTicket.objects.filter(status__in=[SupportTicket.STATUS_OPEN, SupportTicket.STATUS_ANSWERED])
        if request.user.is_authenticated:
            support_ticket = support_qs.filter(models.Q(user=request.user) | models.Q(session_key=request.session.session_key)).order_by("-updated_at").first()
        else:
            support_ticket = support_qs.filter(session_key=request.session.session_key).order_by("-updated_at").first()
        if support_ticket:
            support_messages = support_ticket.messages.select_related("author")

    featured_courses = Course.objects.filter(status="open").order_by("title")[:2]
    return render(
        request,
        "courses/home.html",
        {
            "featured_courses": featured_courses,
            "support_ticket": support_ticket,
            "support_messages": support_messages,
        },
    )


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
    if _is_reviewer(request.user) and not request.user.is_staff:
        return redirect("reviewer-queue")

    if not Course.objects.exists():
        seed_demo_courses()
    profile, _ = Profile.objects.get_or_create(user=request.user)
    all_courses = Course.objects.exclude(status="archived").prefetch_related("modules")
    my_courses = Course.objects.filter(enrollments__user=request.user).exclude(status="archived").prefetch_related("modules")
    is_reviewer = _is_reviewer(request.user)
    if is_reviewer:
        my_courses = all_courses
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
            "is_reviewer": is_reviewer,
            "is_curator": request.user.groups.filter(name="curator").exists(),
        },
    )


@login_required
def reviewer_courses(request):
    if not _is_reviewer(request.user) and not request.user.is_staff:
        return HttpResponseForbidden("Reviewer access required")

    profile, _ = Profile.objects.get_or_create(user=request.user)
    courses = (
        Course.objects.filter(reviewer_assignments__reviewer=request.user)
        .exclude(status="archived")
        .prefetch_related("modules")
        .distinct()
        .order_by("title")
    )
    course_ids = list(courses.values_list("id", flat=True))
    return render(
        request,
        "courses/dashboard.html",
        {
            "courses": courses,
            "my_courses": courses,
            "my_course_ids": course_ids,
            "active_tab": "all",
            "profile": profile,
            "is_reviewer": True,
            "is_curator": request.user.groups.filter(name="curator").exists(),
            "reviewer_courses_page": True,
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

    full_name = " ".join(part for part in [user.last_name, user.first_name, profile.middle_name] if part).strip()
    if not full_name:
        full_name = user.get_full_name() or user.username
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
    if _is_reviewer(request.user) and not request.user.is_staff and not _reviewer_can_access_course(request.user, course):
        messages.error(request, "Этот курс не назначен вам для ревью.")
        return redirect("reviewer-courses")
    enrollment = Enrollment.objects.select_related("selected_launch").filter(user=request.user, course=course).first()
    reviewer_has_access = _reviewer_can_access_course(request.user, course)
    is_owned = bool(enrollment) or reviewer_has_access
    today = datetime.utcnow().date()
    is_launch_locked = (
        bool(enrollment and enrollment.selected_launch and enrollment.selected_launch.starts_at > today)
        and not request.user.is_staff
        and not reviewer_has_access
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
            "has_curator_chat": bool(group_chat and group_chat.curator_id),
            "curator_name": (group_chat.curator.get_full_name() or group_chat.curator.username) if group_chat and group_chat.curator_id else "",
            "chat_unread_count": _group_unread_count_for_user(group_chat, request.user) if group_chat else 0,
            "is_reviewer": reviewer_has_access,
        },
    )


@login_required
def course_buy(request, slug):
    course = get_object_or_404(Course, slug=slug, status__in=["open", "coming_soon"])
    launches = course.launches.filter(is_active=True).order_by("starts_at")
    context = {"course": course, "launches": launches}
    if request.method == "POST":
        launch_id = request.POST.get("launch_id")
        selected_launch = launches.filter(pk=launch_id).first() if launch_id else None
        if not selected_launch:
            messages.error(request, "Выберите дату запуска группы.")
            return render(request, "courses/course_purchase.html", context)

        if settings.YOOKASSA_TEST_MODE:
            payment = _create_stub_course_payment(request.user, course, selected_launch)
            context.update(
                {
                    "selected_launch": selected_launch,
                    "payment": payment,
                    "is_yookassa_stub": True,
                }
            )
            return render(request, "courses/course_purchase.html", context)

        try:
            payment = _create_yookassa_course_payment(request, course, selected_launch)
        except ImproperlyConfigured:
            messages.error(request, "ЮKassa не настроена: добавьте YOOKASSA_SHOP_ID и YOOKASSA_SECRET_KEY в .env.")
            return render(request, "courses/course_purchase.html", context)
        except Exception:
            messages.error(request, "Не удалось создать платеж в ЮKassa. Попробуйте еще раз.")
            return render(request, "courses/course_purchase.html", context)

        if payment.status == CoursePayment.STATUS_SUCCEEDED and payment.paid:
            _grant_course_access(payment)
            messages.success(request, "Оплата через ЮKassa прошла успешно. Курс добавлен в ваши курсы.")
            return redirect("course-detail", slug=course.slug)
        if not payment.confirmation_token:
            messages.error(request, "ЮKassa не вернула токен для платежного виджета.")
            return render(request, "courses/course_purchase.html", context)

        context.update(
            {
                "selected_launch": selected_launch,
                "payment": payment,
                "payment_return_url": request.build_absolute_uri(
                    reverse("course-payment-return", kwargs={"payment_id": payment.id})
                ),
            }
        )
    return render(request, "courses/course_purchase.html", context)


def _create_stub_course_payment(user, course, selected_launch):
    payment_id = uuid.uuid4()
    return CoursePayment.objects.create(
        user=user,
        course=course,
        selected_launch=selected_launch,
        amount=course.price,
        currency="RUB",
        yookassa_payment_id=f"stub-{payment_id}",
        idempotence_key=str(payment_id),
        confirmation_token=f"stub-token-{payment_id}",
        status=CoursePayment.STATUS_PENDING,
        paid=False,
        raw_response={"provider": "yookassa_stub", "test_mode": True},
    )


def _configure_yookassa():
    if not settings.YOOKASSA_SHOP_ID or not settings.YOOKASSA_SECRET_KEY:
        raise ImproperlyConfigured("YooKassa credentials are not configured")
    try:
        from yookassa import Configuration
    except ImportError as exc:
        raise ImproperlyConfigured("YooKassa SDK is not installed") from exc
    Configuration.account_id = settings.YOOKASSA_SHOP_ID
    Configuration.secret_key = settings.YOOKASSA_SECRET_KEY


def _payment_to_json(payment):
    try:
        return json.loads(payment.json())
    except Exception:
        return {}


def _default_group_title(course, launch):
    launch_label = launch.title or launch.starts_at.strftime("%d.%m.%Y")
    return f"{course.title} · {launch_label}"


def _ensure_group_for_launch(course, launch):
    if not launch:
        return None
    curator = launch.curator
    fallback_curator = User.objects.filter(is_staff=True).order_by("id").first()
    group_curator = curator or fallback_curator
    if not group_curator:
        return None
    if not launch.curator_id:
        launch.curator = group_curator
        launch.save(update_fields=["curator"])
    group, created = CuratorGroup.objects.get_or_create(
        course=course,
        launch=launch,
        defaults={
            "curator": group_curator,
            "title": _default_group_title(course, launch),
        },
    )
    update_fields = []
    if curator and group.curator_id != curator.id:
        group.curator = curator
        update_fields.append("curator")
    if not group.title:
        group.title = _default_group_title(course, launch)
        update_fields.append("title")
    if update_fields:
        group.save(update_fields=update_fields)
    return group


def _sync_enrollment_group(enrollment):
    if not enrollment.selected_launch_id:
        return None
    group = _ensure_group_for_launch(enrollment.course, enrollment.selected_launch)
    if not group:
        return None
    CuratorGroupMember.objects.filter(
        student=enrollment.user,
        group__course=enrollment.course,
    ).exclude(group=group).delete()
    CuratorGroupMember.objects.get_or_create(group=group, student=enrollment.user)
    return group


def _grant_course_access(payment_record):
    enrollment, created = Enrollment.objects.get_or_create(
        user=payment_record.user,
        course=payment_record.course,
        defaults={
            "selected_launch": payment_record.selected_launch,
            "price_paid": payment_record.amount,
        },
    )
    if not created:
        enrollment.selected_launch = payment_record.selected_launch
        enrollment.price_paid = payment_record.amount
        enrollment.save(update_fields=["selected_launch", "price_paid"])
    _sync_enrollment_group(enrollment)
    return enrollment


def _sync_yookassa_payment(payment_record):
    _configure_yookassa()
    from yookassa import Payment

    remote_payment = Payment.find_one(payment_record.yookassa_payment_id)
    payment_record.status = remote_payment.status
    payment_record.paid = bool(remote_payment.paid)
    payment_record.raw_response = _payment_to_json(remote_payment)
    payment_record.save(update_fields=["status", "paid", "raw_response", "updated_at"])

    if payment_record.status == CoursePayment.STATUS_SUCCEEDED and payment_record.paid:
        _grant_course_access(payment_record)
    return payment_record


def _create_yookassa_course_payment(request, course, selected_launch):
    _configure_yookassa()
    from yookassa import Payment

    payment_record = CoursePayment.objects.create(
        user=request.user,
        course=course,
        selected_launch=selected_launch,
        amount=course.price,
        currency="RUB",
        idempotence_key=str(uuid.uuid4()),
    )
    payment = Payment.create(
        {
            "amount": {
                "value": f"{course.price:.2f}",
                "currency": "RUB",
            },
            "capture": True,
            "confirmation": {
                "type": "embedded",
            },
            "description": f"Оплата курса {course.title}",
            "metadata": {
                "course_payment_id": str(payment_record.id),
                "course_id": str(course.id),
                "user_id": str(request.user.id),
                "launch_id": str(selected_launch.id),
            },
        },
        payment_record.idempotence_key,
    )

    payment_record.yookassa_payment_id = payment.id
    payment_record.status = payment.status
    payment_record.paid = bool(payment.paid)
    payment_record.confirmation_url = getattr(payment.confirmation, "confirmation_url", "") or ""
    payment_record.confirmation_token = getattr(payment.confirmation, "confirmation_token", "") or ""
    payment_record.raw_response = _payment_to_json(payment)
    payment_record.save(
        update_fields=[
            "yookassa_payment_id",
            "status",
            "paid",
            "confirmation_url",
            "confirmation_token",
            "raw_response",
            "updated_at",
        ]
    )
    return payment_record


@login_required
def course_payment_return(request, payment_id):
    payment_record = get_object_or_404(
        CoursePayment.objects.select_related("course", "selected_launch", "user"),
        pk=payment_id,
        user=request.user,
    )
    if not payment_record.yookassa_payment_id:
        messages.error(request, "Платеж еще не был создан.")
        return redirect("course-buy", slug=payment_record.course.slug)

    try:
        payment_record = _sync_yookassa_payment(payment_record)
    except ImproperlyConfigured:
        messages.error(request, "ЮKassa не настроена. Невозможно проверить платеж.")
        return redirect("course-buy", slug=payment_record.course.slug)
    except Exception:
        messages.error(request, "Не удалось проверить статус платежа. Попробуйте обновить страницу позже.")
        return redirect("course-buy", slug=payment_record.course.slug)

    if payment_record.status == CoursePayment.STATUS_SUCCEEDED and payment_record.paid:
        messages.success(request, "Оплата через ЮKassa прошла успешно. Курс добавлен в ваши курсы.")
        return redirect("course-detail", slug=payment_record.course.slug)

    if payment_record.status == CoursePayment.STATUS_CANCELED:
        messages.error(request, "Платеж отменен. Вы можете попробовать оплатить курс еще раз.")
    else:
        messages.info(request, "Платеж пока не подтвержден ЮKassa. Если деньги списались, обновите статус позже.")
    return redirect("course-buy", slug=payment_record.course.slug)


@login_required
def course_payment_stub_confirm(request, payment_id):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if not settings.YOOKASSA_TEST_MODE:
        return HttpResponseForbidden("Test payments are disabled")

    payment_record = get_object_or_404(
        CoursePayment.objects.select_related("course", "selected_launch", "user"),
        pk=payment_id,
        user=request.user,
        yookassa_payment_id__startswith="stub-",
    )
    payment_record.status = CoursePayment.STATUS_SUCCEEDED
    payment_record.paid = True
    payment_record.raw_response = {
        **(payment_record.raw_response or {}),
        "status": CoursePayment.STATUS_SUCCEEDED,
        "paid": True,
    }
    payment_record.save(update_fields=["status", "paid", "raw_response", "updated_at"])
    _grant_course_access(payment_record)
    messages.success(request, "Тестовая оплата через ЮKassa прошла успешно. Курс добавлен в ваши курсы.")
    launches = payment_record.course.launches.filter(is_active=True).order_by("starts_at")
    return render(
        request,
        "courses/course_purchase.html",
        {
            "course": payment_record.course,
            "launches": launches,
            "selected_launch": payment_record.selected_launch,
            "payment": payment_record,
            "is_yookassa_stub": True,
            "receipt_ready": True,
        },
    )


def _receipt_font_name():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            font_name = "ReceiptFont"
            if font_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(font_name, path))
            return font_name
    return "Helvetica"


@login_required
def course_payment_receipt_pdf(request, payment_id):
    payment_record = get_object_or_404(
        CoursePayment.objects.select_related("course", "selected_launch", "user"),
        pk=payment_id,
        user=request.user,
        paid=True,
        status=CoursePayment.STATUS_SUCCEEDED,
    )

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    font_name = _receipt_font_name()
    left = 24 * mm
    top = height - 28 * mm

    pdf.setFillColor(colors.HexColor("#111827"))
    pdf.setFont(font_name, 22)
    pdf.drawString(left, top, "ЮKassa")
    pdf.setFont(font_name, 12)
    pdf.setFillColor(colors.HexColor("#6b7280"))
    pdf.drawString(left, top - 8 * mm, "Кассовый чек · тестовый режим")

    pdf.setStrokeColor(colors.HexColor("#d1d5db"))
    pdf.line(left, top - 16 * mm, width - left, top - 16 * mm)

    rows = [
        ("Статус", "Оплачено"),
        ("Номер платежа", payment_record.yookassa_payment_id),
        ("Дата платежа", payment_record.updated_at.strftime("%d.%m.%Y %H:%M")),
        ("Покупатель", payment_record.user.get_full_name() or payment_record.user.username),
        ("Email", payment_record.user.email or payment_record.user.username),
        ("Курс", payment_record.course.title),
        (
            "Запуск",
            payment_record.selected_launch.starts_at.strftime("%d.%m.%Y")
            if payment_record.selected_launch
            else "Не выбран",
        ),
        ("Способ оплаты", "ЮKassa · тестовая карта"),
        ("Сумма", f"{payment_record.amount:.2f} {payment_record.currency}"),
    ]

    y = top - 30 * mm
    pdf.setFont(font_name, 11)
    for label, value in rows:
        pdf.setFillColor(colors.HexColor("#6b7280"))
        pdf.drawString(left, y, label)
        pdf.setFillColor(colors.HexColor("#111827"))
        pdf.drawRightString(width - left, y, str(value))
        y -= 9 * mm

    pdf.setFillColor(colors.HexColor("#111827"))
    pdf.setFont(font_name, 13)
    pdf.drawString(left, y - 5 * mm, "Итого")
    pdf.drawRightString(width - left, y - 5 * mm, f"{payment_record.amount:.2f} {payment_record.currency}")

    pdf.setFillColor(colors.HexColor("#6b7280"))
    pdf.setFont(font_name, 9)
    pdf.drawString(left, 28 * mm, "Документ сформирован учебной платформой DLP.")
    pdf.drawString(left, 22 * mm, "Это тестовая заглушка чека: фискализация и реальная оплата не выполнялись.")
    pdf.showPage()
    pdf.save()

    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="yookassa_receipt_{payment_record.id}.pdf"'
    return response


@csrf_exempt
def yookassa_webhook(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"detail": "Invalid JSON"}, status=400)

    payment_data = payload.get("object") or {}
    yookassa_payment_id = payment_data.get("id")
    if not yookassa_payment_id:
        return JsonResponse({"detail": "Payment id is required"}, status=400)

    payment_record = CoursePayment.objects.filter(yookassa_payment_id=yookassa_payment_id).first()
    if not payment_record:
        return JsonResponse({"ok": True})

    try:
        _sync_yookassa_payment(payment_record)
    except Exception:
        return JsonResponse({"detail": "Unable to sync payment"}, status=500)

    return JsonResponse({"ok": True})


@login_required
def lesson_detail(request, pk):
    try:
        lesson = Lesson.objects.select_related("module__course").prefetch_related("attachments").get(pk=pk)
    except Lesson.DoesNotExist:
        messages.error(request, "Урок не найден.")
        return redirect("dashboard")

    if not _can_access_lesson(request.user, lesson):
        messages.error(request, "Сначала получите доступ к курсу.")
        if _is_reviewer(request.user) and not request.user.is_staff:
            return redirect("reviewer-courses")
        return redirect("course-detail", slug=lesson.module.course.slug)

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
        and not _is_reviewer(request.user)
    ):
        messages.info(
            request,
            f"Уроки откроются {enrollment.selected_launch.starts_at.strftime('%d.%m.%Y')}.",
        )
        return redirect("course-detail", slug=lesson.module.course.slug)

    LessonProgress.objects.get_or_create(user=request.user, lesson=lesson)

    if lesson.lesson_type == "homework" and not _is_reviewer(request.user):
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


def _is_reviewer(user):
    return user.groups.filter(name="reviewer").exists()


def _reviewer_course_ids(user):
    if not _is_reviewer(user):
        return Course.objects.none().values_list("id", flat=True)
    return CourseReviewerAssignment.objects.filter(reviewer=user).values_list("course_id", flat=True)


def _reviewer_can_access_course(user, course):
    if user.is_staff or user.is_superuser:
        return True
    if not _is_reviewer(user) or course.status == "archived":
        return False
    return CourseReviewerAssignment.objects.filter(reviewer=user, course=course).exists()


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


def _user_can_use_direct_chat(user, group, student_id):
    if user.is_staff:
        return True
    if group.curator_id == user.id:
        return True
    return user.id == student_id and CuratorGroupMember.objects.filter(group=group, student=user).exists()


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
        return_qs = (request.POST.get("return_qs") or "").strip()
        target_user = get_object_or_404(User, pk=user_id)

        if target_user == request.user:
            messages.error(request, "Нельзя менять роль самому себе через этот экран.")
            return redirect("admin-users")

        if role == "student":
            target_user.is_staff = False
            target_user.is_superuser = False
            target_user.groups.remove(reviewer_group)
            target_user.groups.remove(curator_group)
            target_user.reviewer_course_assignments.all().delete()
        elif role == "admin":
            target_user.is_staff = True
            target_user.is_superuser = False
            target_user.groups.remove(reviewer_group)
            target_user.groups.remove(curator_group)
            target_user.reviewer_course_assignments.all().delete()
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
            target_user.reviewer_course_assignments.all().delete()
        else:
            messages.error(request, "Неизвестная роль.")
            return redirect("admin-users")

        target_user.save(update_fields=["is_staff", "is_superuser"])
        messages.success(request, f"Роль пользователя {target_user.username} обновлена.")
        redirect_url = reverse("admin-users")
        if return_qs:
            redirect_url = f"{redirect_url}?{return_qs}"
        return redirect(redirect_url)

    q = (request.GET.get("q") or "").strip()
    role_filter = (request.GET.get("role") or "all").strip()
    if role_filter not in {"all", "student", "admin", "reviewer", "curator", "superuser"}:
        role_filter = "all"

    users = User.objects.all()
    if q:
        users = users.filter(
            Q(username__icontains=q)
            | Q(email__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
        )
    users = users.order_by("id")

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
        if role_filter != "all" and role != role_filter:
            continue
        users_with_roles.append({"user": user, "role": role})

    return render(
        request,
        "courses/admin_users.html",
        {
            "users_with_roles": users_with_roles,
            "filters": {"q": q, "role": role_filter},
            "return_qs": request.GET.urlencode(),
        },
    )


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
    if date_from and date_to and date_from > date_to:
        messages.error(request, "Дата начала периода не может быть больше даты окончания.")
        return redirect("admin-stats")

    sales_qs = Enrollment.objects.select_related("course", "user")
    if date_from:
        sales_qs = sales_qs.filter(created_at__date__gte=date_from)
    if date_to:
        sales_qs = sales_qs.filter(created_at__date__lte=date_to)

    decimal_zero = Value(0, output_field=DecimalField(max_digits=10, decimal_places=2))

    sales_by_course = list(
        sales_qs.values("course__title", "course__slug")
        .annotate(sales_count=Count("id"), revenue=Coalesce(Sum("price_paid"), decimal_zero))
        .order_by("-revenue", "-sales_count", "course__title")
    )

    sales_count = sales_qs.count()
    total_revenue = sales_qs.aggregate(total=Coalesce(Sum("price_paid"), decimal_zero))["total"] or 0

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
        ws.append(["Продаж", sales_count, "Выручка", float(total_revenue)])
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
        buffer = BytesIO()
        workbook.save(buffer)
        response.write(buffer.getvalue())
        return response

    overview = {
        "courses_total": Course.objects.count(),
        "courses_open": Course.objects.filter(status="open").count(),
        "courses_archived": Course.objects.filter(status="archived").count(),
        "users_total": User.objects.count(),
        "students_total": User.objects.filter(is_staff=False, is_superuser=False).count(),
        "reviewers_total": User.objects.filter(groups__name="reviewer").distinct().count(),
        "enrollments_total": Enrollment.objects.count(),
        "sales_period_count": sales_count,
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
def admin_learning_analytics(request):
    if not _require_staff(request):
        return redirect("dashboard")

    from learning.models import HomeworkSubmission

    today = timezone.localdate()
    courses = list(
        Course.objects.exclude(status="archived")
        .prefetch_related("modules__lessons", "enrollments__user")
        .order_by("title")
    )
    course_ids = [course.id for course in courses]

    progress_rows = (
        LessonProgress.objects.filter(lesson__module__course_id__in=course_ids)
        .values("lesson__module__course_id", "user_id")
        .annotate(completed=Count("id"), last_progress=Max("completed_at"))
    )
    progress_by_course_user = {
        (row["lesson__module__course_id"], row["user_id"]): row
        for row in progress_rows
    }

    submission_rows = (
        HomeworkSubmission.objects.filter(lesson__module__course_id__in=course_ids)
        .values("lesson__module__course_id", "student_id")
        .annotate(
            total=Count("id"),
            submitted=Count(
                "id",
                filter=Q(
                    status__in=[
                        HomeworkSubmission.STATUS_SUBMITTED,
                        HomeworkSubmission.STATUS_IN_REVIEW,
                        HomeworkSubmission.STATUS_CHANGES,
                        HomeworkSubmission.STATUS_APPROVED,
                    ]
                ),
            ),
            approved=Count("id", filter=Q(status=HomeworkSubmission.STATUS_APPROVED)),
            changes=Count("id", filter=Q(status=HomeworkSubmission.STATUS_CHANGES)),
            in_review=Count(
                "id",
                filter=Q(
                    status__in=[
                        HomeworkSubmission.STATUS_SUBMITTED,
                        HomeworkSubmission.STATUS_IN_REVIEW,
                    ]
                ),
            ),
            last_submission=Max("updated_at"),
        )
    )
    submissions_by_course_user = {
        (row["lesson__module__course_id"], row["student_id"]): row
        for row in submission_rows
    }

    course_cards = []
    risk_students = []
    totals = {
        "students": 0,
        "completed_lessons": 0,
        "possible_lessons": 0,
        "submitted_homeworks": 0,
        "approved_homeworks": 0,
        "expected_homeworks": 0,
        "inactive_students": 0,
    }

    for course in courses:
        lessons = [lesson for module in course.modules.all() for lesson in module.lessons.all()]
        lesson_count = len(lessons)
        homework_count = len([lesson for lesson in lessons if lesson.lesson_type == "homework"])
        enrollments = list(course.enrollments.all())
        student_count = len(enrollments)

        completed_lessons = 0
        submitted_homeworks = 0
        approved_homeworks = 0
        changes_homeworks = 0
        in_review_homeworks = 0
        inactive_days_sum = 0
        inactive_students = 0
        course_risk_count = 0

        for enrollment in enrollments:
            progress = progress_by_course_user.get((course.id, enrollment.user_id), {})
            submissions = submissions_by_course_user.get((course.id, enrollment.user_id), {})
            user_completed = progress.get("completed") or 0
            user_submitted = submissions.get("submitted") or 0
            user_approved = submissions.get("approved") or 0
            completed_lessons += user_completed
            submitted_homeworks += user_submitted
            approved_homeworks += user_approved
            changes_homeworks += submissions.get("changes") or 0
            in_review_homeworks += submissions.get("in_review") or 0

            activity_candidates = [enrollment.created_at]
            if progress.get("last_progress"):
                activity_candidates.append(progress["last_progress"])
            if submissions.get("last_submission"):
                activity_candidates.append(submissions["last_submission"])
            last_activity = max(activity_candidates)
            inactive_days = max((today - last_activity.date()).days, 0)
            inactive_days_sum += inactive_days
            if inactive_days >= 7:
                inactive_students += 1

            user_progress_pct = round((user_completed / lesson_count) * 100) if lesson_count else 0
            homework_completion_pct = round((user_approved / homework_count) * 100) if homework_count else 100
            is_risk = inactive_days >= 14 or (student_count and user_progress_pct < 35 and inactive_days >= 7)
            if is_risk:
                course_risk_count += 1
                risk_students.append(
                    {
                        "course": course,
                        "user": enrollment.user,
                        "inactive_days": inactive_days,
                        "progress_pct": user_progress_pct,
                        "homework_pct": homework_completion_pct,
                        "last_activity": last_activity,
                    }
                )

        possible_lessons = student_count * lesson_count
        expected_homeworks = student_count * homework_count
        progress_pct = round((completed_lessons / possible_lessons) * 100) if possible_lessons else 0
        homework_submit_pct = round((submitted_homeworks / expected_homeworks) * 100) if expected_homeworks else 0
        homework_approve_pct = round((approved_homeworks / expected_homeworks) * 100) if expected_homeworks else 0
        inactive_pct = round((inactive_students / student_count) * 100) if student_count else 0
        avg_inactive_days = round(inactive_days_sum / student_count, 1) if student_count else 0
        engagement_score = max(0, min(100, round(progress_pct * 0.45 + homework_approve_pct * 0.35 + max(0, 100 - avg_inactive_days * 4) * 0.2)))

        totals["students"] += student_count
        totals["completed_lessons"] += completed_lessons
        totals["possible_lessons"] += possible_lessons
        totals["submitted_homeworks"] += submitted_homeworks
        totals["approved_homeworks"] += approved_homeworks
        totals["expected_homeworks"] += expected_homeworks
        totals["inactive_students"] += inactive_students

        course_cards.append(
            {
                "course": course,
                "student_count": student_count,
                "lesson_count": lesson_count,
                "homework_count": homework_count,
                "completed_lessons": completed_lessons,
                "possible_lessons": possible_lessons,
                "progress_pct": progress_pct,
                "submitted_homeworks": submitted_homeworks,
                "approved_homeworks": approved_homeworks,
                "changes_homeworks": changes_homeworks,
                "in_review_homeworks": in_review_homeworks,
                "expected_homeworks": expected_homeworks,
                "homework_submit_pct": homework_submit_pct,
                "homework_approve_pct": homework_approve_pct,
                "avg_inactive_days": avg_inactive_days,
                "inactive_students": inactive_students,
                "inactive_pct": inactive_pct,
                "risk_count": course_risk_count,
                "engagement_score": engagement_score,
            }
        )

    overview = {
        "courses_count": len(courses),
        "students": totals["students"],
        "progress_pct": round((totals["completed_lessons"] / totals["possible_lessons"]) * 100) if totals["possible_lessons"] else 0,
        "homework_submit_pct": round((totals["submitted_homeworks"] / totals["expected_homeworks"]) * 100) if totals["expected_homeworks"] else 0,
        "homework_approve_pct": round((totals["approved_homeworks"] / totals["expected_homeworks"]) * 100) if totals["expected_homeworks"] else 0,
        "inactive_students": totals["inactive_students"],
    }
    risk_students = sorted(risk_students, key=lambda item: (item["inactive_days"], -item["progress_pct"]), reverse=True)[:12]
    top_courses = sorted(course_cards, key=lambda item: item["engagement_score"], reverse=True)[:5]

    return render(
        request,
        "courses/admin_learning_analytics.html",
        {
            "overview": overview,
            "course_cards": course_cards,
            "risk_students": risk_students,
            "top_courses": top_courses,
        },
    )


@login_required
def admin_support(request):
    if not _require_staff(request):
        return redirect("dashboard")

    status_filter = (request.GET.get("status") or "active").strip()
    tickets = SupportTicket.objects.select_related("user").prefetch_related("messages")
    if status_filter == "closed":
        tickets = tickets.filter(status=SupportTicket.STATUS_CLOSED)
    elif status_filter == "all":
        tickets = tickets.all()
    else:
        status_filter = "active"
        tickets = tickets.exclude(status=SupportTicket.STATUS_CLOSED)

    return render(
        request,
        "courses/admin_support.html",
        {
            "tickets": tickets,
            "status_filter": status_filter,
        },
    )


@login_required
def admin_support_detail(request, ticket_id):
    if not _require_staff(request):
        return redirect("dashboard")

    ticket = get_object_or_404(SupportTicket.objects.select_related("user"), pk=ticket_id)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "reply":
            text = (request.POST.get("reply_text") or "").strip()
            if text:
                SupportMessage.objects.create(
                    ticket=ticket,
                    author=request.user,
                    text=text,
                    is_staff_reply=True,
                )
                ticket.status = SupportTicket.STATUS_ANSWERED
                ticket.save(update_fields=["status", "updated_at"])
                messages.success(request, "Ответ отправлен.")
            else:
                messages.error(request, "Введите текст ответа.")
        elif action == "close":
            ticket.status = SupportTicket.STATUS_CLOSED
            ticket.save(update_fields=["status", "updated_at"])
            messages.info(request, "Обращение закрыто.")
            return redirect("admin-support")
        elif action == "reopen":
            ticket.status = SupportTicket.STATUS_OPEN
            ticket.save(update_fields=["status", "updated_at"])
            messages.info(request, "Обращение снова открыто.")
        return redirect("admin-support-detail", ticket_id=ticket.id)

    return render(
        request,
        "courses/admin_support_detail.html",
        {
            "ticket": ticket,
            "ticket_messages": ticket.messages.select_related("author"),
        },
    )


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
            if not launch.curator_id:
                launch.curator = request.user
                launch.save(update_fields=["curator"])

            group, _ = CuratorGroup.objects.get_or_create(
                course=course,
                launch=launch,
                defaults={
                    "curator": launch.curator or request.user,
                    "title": title or _default_group_title(course, launch),
                },
            )
            update_fields = []
            if title and group.title != title:
                group.title = title
                update_fields.append("title")
            if launch.curator_id and group.curator_id != launch.curator_id:
                group.curator = launch.curator
                update_fields.append("curator")
            if update_fields:
                group.save(update_fields=update_fields)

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
        elif action == "transfer_member":
            member_id = request.POST.get("member_id")
            launch_id = request.POST.get("launch_id")
            member = get_object_or_404(CuratorGroupMember.objects.select_related("student"), pk=member_id, group=group)
            target_launch = get_object_or_404(CourseLaunch, pk=launch_id, course=group.course)
            enrollment = Enrollment.objects.filter(user=member.student, course=group.course).first()
            if enrollment:
                enrollment.selected_launch = target_launch
                enrollment.save(update_fields=["selected_launch"])
            target_group = _ensure_group_for_launch(group.course, target_launch)
            if target_group:
                CuratorGroupMember.objects.filter(student=member.student, group__course=group.course).exclude(group=target_group).delete()
                CuratorGroupMember.objects.get_or_create(group=target_group, student=member.student)
                messages.success(request, f"Студент перенесён в запуск {target_launch.starts_at.strftime('%d.%m.%Y')}.")
                return redirect("curator-group-detail", group_id=target_group.id)
            messages.error(request, "Не удалось перенести студента: у запуска не выбран куратор.")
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
    launches = group.course.launches.filter(is_active=True).order_by("starts_at", "id")

    return render(
        request,
        "courses/curator_group_detail.html",
        {
            "group": group,
            "members": members,
            "candidates": candidates,
            "group_messages": group_messages,
            "launches": launches,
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
def curator_student_chat(request, group_id, student_id):
    group = get_object_or_404(CuratorGroup.objects.select_related("course", "launch", "curator"), pk=group_id)
    if not (request.user.is_staff or group.curator_id == request.user.id):
        return HttpResponseForbidden("Curator access required")

    member = get_object_or_404(CuratorGroupMember.objects.select_related("student"), group=group, student_id=student_id)
    student = member.student

    if request.method == "POST":
        text = (request.POST.get("message_text") or "").strip()
        if text:
            CuratorDirectMessage.objects.create(
                group=group,
                student=student,
                author=request.user,
                text=text,
            )
            messages.success(request, "Сообщение отправлено студенту.")
        return redirect("curator-student-chat", group_id=group.id, student_id=student.id)

    direct_messages = CuratorDirectMessage.objects.filter(group=group, student=student).select_related("author")
    return render(
        request,
        "courses/curator_student_chat.html",
        {
            "group": group,
            "student": student,
            "direct_messages": direct_messages,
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
    reviewer_group, _ = Group.objects.get_or_create(name="reviewer")
    curator_group, _ = Group.objects.get_or_create(name="curator")
    reviewer_assignments = course.reviewer_assignments.select_related("reviewer")
    assigned_reviewer_ids = reviewer_assignments.values_list("reviewer_id", flat=True)
    reviewer_candidates = (
        User.objects.filter(groups=reviewer_group, is_active=True)
        .exclude(id__in=assigned_reviewer_ids)
        .order_by("username")
    )
    curator_candidates = (
        User.objects.filter(is_active=True)
        .filter(Q(groups=curator_group) | Q(is_staff=True))
        .distinct()
        .order_by("username")
    )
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
            "reviewer_assignments": reviewer_assignments,
            "reviewer_candidates": reviewer_candidates,
            "curator_candidates": curator_candidates,
        },
    )


@login_required
def admin_course_reviewer_add(request, slug):
    if not _require_staff(request):
        return redirect("dashboard")

    course = get_object_or_404(Course, slug=slug)
    if request.method == "POST":
        reviewer_id = request.POST.get("reviewer_id")
        reviewer_group, _ = Group.objects.get_or_create(name="reviewer")
        reviewer = User.objects.filter(pk=reviewer_id, groups=reviewer_group, is_active=True).first()
        if reviewer:
            CourseReviewerAssignment.objects.get_or_create(course=course, reviewer=reviewer)
            messages.success(request, f"Ревьюер {reviewer.username} назначен на курс.")
        else:
            messages.error(request, "Выберите активного пользователя с ролью ревьюера.")
    return redirect("admin-course-edit", slug=course.slug)


@login_required
def admin_course_reviewer_remove(request, assignment_id):
    if not _require_staff(request):
        return redirect("dashboard")

    assignment = get_object_or_404(CourseReviewerAssignment.objects.select_related("course", "reviewer"), pk=assignment_id)
    course_slug = assignment.course.slug
    if request.method == "POST":
        messages.info(request, f"Ревьюер {assignment.reviewer.username} снят с курса.")
        assignment.delete()
    return redirect("admin-course-edit", slug=course_slug)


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
            _ensure_group_for_launch(course, launch)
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
            _ensure_group_for_launch(launch.course, launch)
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
    if _is_reviewer(user):
        return _reviewer_can_access_course(user, lesson.module.course)
    return Enrollment.objects.filter(user=user, course=lesson.module.course).exists()


def _can_access_course(user, course):
    if user.is_staff or user.is_superuser:
        return True
    if _is_reviewer(user):
        return _reviewer_can_access_course(user, course)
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
def api_curator_direct_chat(request):
    course_id = request.GET.get("course_id") or request.POST.get("course_id")
    group_id = request.GET.get("group_id") or request.POST.get("group_id")
    student_id = request.GET.get("student_id") or request.POST.get("student_id")

    group = None
    if group_id:
        group = get_object_or_404(CuratorGroup.objects.select_related("curator", "course"), pk=group_id)
    elif course_id:
        course = get_object_or_404(Course, pk=course_id)
        if not _can_access_course(request.user, course):
            return JsonResponse({"detail": "Forbidden"}, status=403)
        group = _student_group_for_course(request.user, course)
    else:
        return JsonResponse({"detail": "course_id or group_id is required"}, status=400)

    if not group:
        return JsonResponse({"count": 0, "curator": "", "results": []})

    if student_id:
        try:
            student_id = int(student_id)
        except (TypeError, ValueError):
            return JsonResponse({"detail": "Invalid student_id"}, status=400)
    else:
        student_id = request.user.id

    if not _user_can_use_direct_chat(request.user, group, student_id):
        return JsonResponse({"detail": "Forbidden"}, status=403)

    student = get_object_or_404(User, pk=student_id)

    if request.method == "POST":
        text = (request.POST.get("text") or "").strip()
        if not text:
            return JsonResponse({"detail": "text is required"}, status=400)
        CuratorDirectMessage.objects.create(
            group=group,
            student=student,
            author=request.user,
            text=text,
        )

    if request.method not in {"GET", "POST"}:
        return JsonResponse({"detail": "Method not allowed"}, status=405)

    messages_qs = CuratorDirectMessage.objects.filter(group=group, student=student).select_related("author").order_by("created_at", "id")[:120]
    results = [
        {
            "id": msg.id,
            "author": msg.author.get_full_name() or msg.author.username,
            "is_mine": msg.author_id == request.user.id,
            "is_curator": msg.author_id == group.curator_id or msg.author.is_staff,
            "text": msg.text,
            "created_at": msg.created_at.strftime("%d.%m.%Y %H:%M"),
        }
        for msg in messages_qs
    ]
    return JsonResponse(
        {
            "count": len(results),
            "curator": group.curator.get_full_name() or group.curator.username,
            "student": student.get_full_name() or student.username,
            "results": results,
        }
    )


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

    if request.user.is_staff:
        course_ids = Course.objects.exclude(status="archived").values_list("id", flat=True)
    elif _is_reviewer(request.user):
        course_ids = _reviewer_course_ids(request.user)
    else:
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
