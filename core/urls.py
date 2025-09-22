from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register(r'specs', views.APISpecViewSet)
router.register(r'test-runs', views.TestRunViewSet)

urlpatterns = [
    path('', include(router.urls)),
    path('config/<int:spec_id>/', views.test_configuration, name='test-configuration'),
    path('flaky-endpoints/', views.flaky_endpoints, name='flaky-endpoints'),
    path('dashboard-stats/', views.dashboard_stats, name='dashboard-stats'),
    path('generate-export/', views.generate_export, name='generate-export'),
    path('exports/<int:export_id>/download/', views.download_export, name='download-export'),
    path('recent-exports/', views.recent_exports, name='recent-exports'),
]