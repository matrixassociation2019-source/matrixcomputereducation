from django.urls import path
from . import views

app_name = "centers"

urlpatterns = [
    path("", views.CenterListView.as_view(), name="center_list"),
    path("create/", views.CenterCreateView.as_view(), name="center_create"),
    path("<int:pk>/", views.CenterDetailView.as_view(), name="center_detail"),
    path("<int:pk>/edit/", views.CenterUpdateView.as_view(), name="center_update"),
    path("<int:pk>/delete/", views.CenterDeleteView.as_view(), name="center_delete"),

    path("capacity/add/", views.CenterCapacityCreateView.as_view(), name="capacity_create"),
    path("capacity/<int:pk>/edit/", views.CenterCapacityUpdateView.as_view(), name="capacity_update"),

    path("categories/", views.BatchCategoryListView.as_view(), name="category_list"),
    path("categories/add/", views.BatchCategoryCreateView.as_view(), name="category_create"),

    path("batches/", views.BatchListView.as_view(), name="batch_list"),
    path("batches/add/", views.BatchCreateView.as_view(), name="batch_create"),
    path("batches/<int:pk>/edit/", views.BatchUpdateView.as_view(), name="batch_update"),
    path("batches/<int:pk>/delete/", views.BatchDeleteView.as_view(), name="batch_delete"),
    path("occupancy-grid/", views.OccupancyGridView.as_view(), name="occupancy_grid"),
    path("trainer-availability/", views.TrainerAvailabilityView.as_view(), name="trainer_availability"),
]