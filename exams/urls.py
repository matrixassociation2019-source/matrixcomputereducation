from django.urls import path
from . import views

app_name = "exams"

urlpatterns = [
    path("", views.ExamListView.as_view(), name="exam_list"),
    path("types/", views.ExamTypeManageView.as_view(), name="exam_types"),
    path("register/", views.StudentExamRegisterView.as_view(), name="exam_register"),
    path("<int:pk>/theory/", views.TrainerTheoryMarksView.as_view(), name="enter_theory"),
    path("<int:pk>/evaluate/", views.ExamManagerEvaluateView.as_view(), name="evaluate_exam"),
    path("<int:pk>/delete/", views.StudentExamDeleteView.as_view(), name="exam_delete"),

    path("<int:pk>/generate-certificate/", views.GenerateCertificateView.as_view(), name="generate_certificate"),
    path("certificates/", views.CertificateListView.as_view(), name="certificate_list"),
    path("certificates/<int:pk>/print/", views.CertificatePrintView.as_view(), name="certificate_print"),
    path("certificates/<int:pk>/status/", views.CertificateHandoverUpdateView.as_view(), name="certificate_status"),
]