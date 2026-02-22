from django.urls import path
from . import views
from learning import views as learning_views


urlpatterns = [
    path("", views.home, name="home"),
    path("courses/<slug:slug>/about/", views.course_sale_page, name="course-sale-page"),
    path("accounts/login/", views.home, name="login"),
    path("app/", views.dashboard, name="dashboard"),
    path("app/profile/", views.profile, name="profile"),
    path("logout/", views.logout_view, name="logout"),
    path("app/courses/<slug:slug>/", views.course_detail, name="course-detail"),
    path("app/courses/<slug:slug>/buy/", views.course_buy, name="course-buy"),
    path("app/lessons/<int:pk>/", views.lesson_detail, name="lesson-detail"),
    path("app/homework/<int:pk>/", learning_views.homework_workspace, name="homework-workspace"),
    path("app/reviewer/homeworks/", learning_views.reviewer_queue, name="reviewer-queue"),
    path("app/reviewer/homeworks/<int:submission_id>/", learning_views.reviewer_submission_detail, name="reviewer-submission"),
    path("app/curator/groups/", views.curator_groups, name="curator-groups"),
    path("app/curator/groups/<int:group_id>/", views.curator_group_detail, name="curator-group-detail"),
    path("app/curator/groups/<int:group_id>/students/<int:student_id>/", views.curator_student_progress, name="curator-student-progress"),
    path("app/curator/groups/<int:group_id>/students/<int:student_id>/profile/", views.curator_student_profile, name="curator-student-profile"),
    # Admin UI
    path("app/admin/courses/", views.admin_courses, name="admin-courses"),
    path("app/admin/stats/", views.admin_stats, name="admin-stats"),
    path("app/admin/users/", views.admin_users, name="admin-users"),
    path("app/admin/courses/<slug:slug>/sale-page/", views.admin_course_sale_page_edit, name="admin-course-sale-page-edit"),
    path("app/admin/courses/<slug:slug>/", views.admin_course_edit, name="admin-course-edit"),
    path("app/admin/courses/<slug:slug>/launches/new/", views.admin_course_launch_create, name="admin-course-launch-create"),
    path("app/admin/launches/<int:launch_id>/update/", views.admin_course_launch_update, name="admin-course-launch-update"),
    path("app/admin/launches/<int:launch_id>/delete/", views.admin_course_launch_delete, name="admin-course-launch-delete"),
    path("app/admin/courses/<slug:slug>/modules/new/", views.admin_module_create, name="admin-module-create"),
    path("app/admin/lessons/<int:pk>/", views.admin_lesson_edit, name="admin-lesson-edit"),
    path("app/admin/modules/<int:module_id>/lessons/new/", views.admin_lesson_create, name="admin-lesson-create"),
    path("app/admin/lessons/<int:pk>/attachments/", views.admin_lesson_attachment_upload, name="admin-lesson-attachment-upload"),
    # API
    path("api/courses/", views.api_courses_list, name="api-courses"),
    path("api/courses/<slug:slug>/", views.api_course_detail, name="api-course-detail"),
    path("api/lessons/<int:pk>/", views.api_lesson_detail, name="api-lesson-detail"),
    path("api/profile/", views.api_profile, name="api-profile"),
    path("api/search/lessons/", views.api_lessons_search, name="api-lessons-search"),
    path("api/group-chat/", views.api_group_chat, name="api-group-chat"),
    path("api/group-chat/mark-read/", views.api_group_chat_mark_read, name="api-group-chat-mark-read"),
    path("api/notes/", views.api_notes, name="api-notes"),
    path("api/notes/<int:note_id>/delete/", views.api_note_delete, name="api-note-delete"),
    path("api/schema/", views.api_schema, name="api-schema"),
    path("api/swagger/", views.swagger_ui, name="api-swagger"),
]
