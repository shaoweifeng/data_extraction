from django.urls import path
from . import api

urlpatterns = [
    path('prompts/', api.prompt_settings),
    path('prompts/<str:action>/', api.prompt_debug),
    path('strategies/', api.strategies),
    path('strategies/<str:action>/', api.strategy_action),
    path('<str:kind>/<int:run_id>/retry/', api.retry),
    path('searches/', api.searches),
    path('searches/<int:run_id>/cancel/', api.cancel_search),
    path('searches/<int:run_id>/', api.search_detail),
    path('searches/<int:run_id>/export/', api.search_export),
    path('sources/', api.sources),
    path('candidates/', api.extract_candidates),
    path('effects/', api.effects),
    path('effects/csv/', api.effect_csv),
    path('effects/<int:effect_id>/', api.effect_detail),
    path('analyses/', api.analyses),
    path('analyses/<int:run_id>/', api.analysis_detail),
    path('analyses/<int:run_id>/download/', api.analysis_download),
]
