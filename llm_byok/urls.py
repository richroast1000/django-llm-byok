from django.urls import path

from . import views

app_name = "llm_byok"

urlpatterns = [
    path("settings/", views.api_key_list, name="api_key_list"),
    path("settings/add-api-key/", views.add_api_key, name="add_api_key"),
    path("settings/delete-api-key/<int:key_id>/", views.delete_api_key, name="delete_api_key"),
    path(
        "settings/configure-llm-provider/<int:provider_id>/",
        views.configure_llm_provider,
        name="configure_llm_provider",
    ),
    path("api/model-versions/", views.get_model_versions, name="get_model_versions"),
]
