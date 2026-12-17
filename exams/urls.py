# exams/urls.py
from django.urls import path
from . import views

app_name = "exams"

urlpatterns = [
    path("", views.ExamSessionListView.as_view(), name="session_list"),
    path("sessions/add/", views.ExamSessionCreateView.as_view(), name="session_create"),
    path("sessions/<int:pk>/", views.ExamSessionDetailView.as_view(), name="session_detail"),
    path("sessions/<int:pk>/edit/", views.ExamSessionUpdateView.as_view(), name="session_edit"),
    path("register/", views.StudentExamRegisterView.as_view(), name="exam_register"),
    path("record/<int:pk>/evaluate/", views.ExamManagerEvaluateView.as_view(), name="evaluate_exam"),
    path("record/<int:pk>/delete/", views.StudentExamDeleteView.as_view(), name="exam_delete"),
    path("types/", views.ExamTypeManageView.as_view(), name="exam_types"),
    path("fee-settlement/", views.TrainerFeeSettlementView.as_view(), name="fee_settlement"),
]