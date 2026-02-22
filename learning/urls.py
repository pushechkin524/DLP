from django.urls import path

from . import views


urlpatterns = [
    path("app/homework/<int:pk>/", views.homework_workspace, name="homework-workspace"),
    path("app/reviewer/homeworks/", views.reviewer_queue, name="reviewer-queue"),
    path("app/reviewer/homeworks/<int:submission_id>/", views.reviewer_submission_detail, name="reviewer-submission"),
]
