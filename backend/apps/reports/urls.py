from django.urls import path

from . import views

urlpatterns = [
    path("reports/", views.report_list),
    path("reports/overview/", views.overview),
    path("reports/<slug:slug>/", views.report),
]
