from django.urls import path
from . import views

urlpatterns = [
    path('', views.catalog, name='tutorial-catalog'),
    path('<int:pk>/', views.detail, name='tutorial-detail'),
    path('<int:pk>/<str:kind>/', views.media, name='tutorial-file'),
]
