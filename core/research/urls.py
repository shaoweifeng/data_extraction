from django.urls import path
from . import api

urlpatterns = [
    path('ai-calls/<int:call_id>/', api.ai_call_detail),
    path('prompts/', api.prompt_settings),
    path('prompts/<str:action>/', api.prompt_debug),
    path('strategies/', api.strategies),
    path('strategies/<int:version_id>/delete-topic/', api.delete_strategy_topic),
    path('strategies/<str:action>/', api.strategy_action),
    path('<str:kind>/<int:run_id>/retry/', api.retry),
    path('searches/', api.searches),
    path('searches/<int:run_id>/cancel/', api.cancel_search),
    path('searches/<int:run_id>/', api.search_detail),
    path('searches/<int:run_id>/export/', api.search_export),
]
