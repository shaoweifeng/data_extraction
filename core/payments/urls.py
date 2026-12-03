from django.urls import path
from core.payments import api
urlpatterns = [path('orders/',api.orders), path('orders/<str:number>/check/',api.check), path('alipay/notify/',api.notify)]
