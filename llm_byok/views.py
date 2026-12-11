import logging

from django.contrib.auth.decorators import login_required
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static

from .conf import get_base_template, get_settings_url_name
from .forms import ConfigureProviderModelsForm, LLMAPIKeyForm
from .models import LLMAPIKey, LLMModelVersion, LLMProvider, LLMProviderDefaultModel
from .services import (
    get_provider_selected_ids,
    get_user_api_keys,
    get_user_available_models_and_providers,
    set_provider_selected_models,
    soft_delete_api_key,
)

logger = logging.getLogger(__name__)


@login_required
def api_key_list(request: HttpRequest) -> HttpResponse:
    api_keys = get_user_api_keys(request.user)
    return render(
        request,
        "llm_byok/api_key_list.html",
        {
            "api_keys": api_keys,
            "byok_base_template": get_base_template(),
            "byok_settings_url_name": get_settings_url_name(),
        },
    )


@login_required
def add_api_key(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        form = LLMAPIKeyForm(request.POST)
        if form.is_valid():
            try:
                api_key = form.save(commit=False)
                api_key.user = request.user
                api_key.save()
                return redirect(get_settings_url_name())
            except DatabaseError as exc:
                logger.exception("Failed saving API key for user %s: %s", request.user.id, exc)
                form.add_error(None, "Unable to save your API key right now. Please try again.")
    else:
        form = LLMAPIKeyForm()

    return render(
        request,
        "llm_byok/add_api_key.html",
        {
            "form": form,
            "byok_base_template": get_base_template(),
            "byok_settings_url_name": get_settings_url_name(),
        },
    )


@login_required
def delete_api_key(request: HttpRequest, key_id: int) -> HttpResponse:
    get_object_or_404(LLMAPIKey, id=key_id, user=request.user)
    if request.method == "POST":
        try:
            soft_delete_api_key(request.user, key_id)
        except DatabaseError as exc:
            logger.exception("Failed deleting API key %s for user %s: %s", key_id, request.user.id, exc)
    return redirect(get_settings_url_name())


@login_required
def configure_llm_provider(request: HttpRequest, provider_id: int) -> HttpResponse:
    provider = get_object_or_404(LLMProvider, id=provider_id, is_active=True)
    if not LLMAPIKey.objects.filter(user=request.user, provider=provider, is_active=True).exists():
        return HttpResponse("No active API key for this provider.", status=403)

    all_versions = (
        LLMModelVersion.objects.filter(
            llm_model__provider=provider,
            is_active=True,
            llm_model__is_active=True,
        )
        .select_related("llm_model")
        .order_by("sort_index")
    )

    if request.method == "POST":
        form = ConfigureProviderModelsForm(request.POST, provider=provider)
        if form.is_valid():
            try:
                selected_ids = [v.id for v in form.cleaned_data["selected_models"]]
                set_provider_selected_models(request.user, provider, selected_ids)
                return redirect(get_settings_url_name())
            except DatabaseError as exc:
                logger.exception(
                    "Failed updating selected models for user %s provider %s: %s",
                    request.user.id,
                    provider.id,
                    exc,
                )
    else:
        form = ConfigureProviderModelsForm(provider=provider)

    selected_ids = get_provider_selected_ids(request.user, provider, all_versions)

    return render(
        request,
        "llm_byok/configure_llm_provider.html",
        {
            "provider": provider,
            "versions": all_versions,
            "selected_ids": selected_ids,
            "form": form,
            "byok_base_template": get_base_template(),
            "byok_settings_url_name": get_settings_url_name(),
        },
    )


@login_required
def get_model_versions(request: HttpRequest) -> JsonResponse:
    provider_id = request.GET.get("provider_id")
    if not provider_id:
        return JsonResponse({"versions": []})

    try:
        provider_id_int = int(provider_id)
    except (TypeError, ValueError):
        return JsonResponse({"versions": []})

    _, versions, models_hidden = get_user_available_models_and_providers(
        request.user, provider_id=provider_id_int
    )
    if not versions.exists():
        return JsonResponse({"versions": []})

    default_version = LLMProviderDefaultModel.objects.filter(provider_id=provider_id_int).first()
    default_version_id = default_version.version_id if default_version else None

    version_data = [
        {
            "id": v.id,
            "name": v.name,
            "provider_icon_url": static(v.llm_model.provider.icon_path) if v.llm_model.provider.icon_path else None,
        }
        for v in versions
    ]

    return JsonResponse(
        {
            "versions": version_data,
            "default_version_id": default_version_id,
            "models_hidden": models_hidden,
        }
    )
