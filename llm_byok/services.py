"""Service layer for BYOK key management, model filtering, and key resolution."""
import logging
from typing import Iterable

from django.db import models, transaction
from django.db.models import QuerySet

from .models import LLMAPIKey, LLMModelVersion, LLMProvider, UserSelectedModel

logger = logging.getLogger(__name__)


def get_user_api_keys(user) -> list[LLMAPIKey]:
    """Return active API keys for *user* annotated with selected_count and total_count."""
    api_keys = list(
        LLMAPIKey.objects.filter(user=user, is_active=True)
        .select_related("provider")
        .order_by("provider__name")
    )
    for key in api_keys:
        total_active = LLMModelVersion.objects.filter(
            llm_model__provider=key.provider,
            is_active=True,
            llm_model__is_active=True,
            llm_model__provider__is_active=True,
        ).count()
        selected_count = UserSelectedModel.objects.filter(
            user=user,
            model_version__llm_model__provider=key.provider,
            model_version__is_active=True,
            model_version__llm_model__is_active=True,
        ).count()
        key.total_count = total_active
        key.selected_count = selected_count if selected_count > 0 else total_active
    return api_keys


def get_user_available_models_and_providers(
    user,
    provider_id: int | None = None,
) -> tuple[list[dict], QuerySet[LLMModelVersion], bool]:
    """Return ``(providers, available_versions, models_hidden)`` for *user*.

    Only providers for which *user* has an active ``LLMAPIKey`` are included.
    If the user has selected specific models for a provider via
    ``UserSelectedModel``, only those models are returned for that provider;
    otherwise all active models for that provider are returned.
    """
    keys_qs = LLMAPIKey.objects.filter(user=user, is_active=True, provider__is_active=True)
    if provider_id is not None:
        keys_qs = keys_qs.filter(provider_id=provider_id)

    provider_ids = list(keys_qs.values_list("provider_id", flat=True).distinct())
    if not provider_ids:
        return [], LLMModelVersion.objects.none(), False

    available_versions = (
        LLMModelVersion.objects.filter(
            llm_model__provider_id__in=provider_ids,
            is_active=True,
            llm_model__is_active=True,
            llm_model__provider__is_active=True,
        )
        .select_related("llm_model", "llm_model__provider")
        .order_by("llm_model__provider__name", "sort_index")
    )
    total_active_count = available_versions.count()

    q_filter = models.Q()
    any_provider_has_selections = False
    for p_id in provider_ids:
        selected_ids = list(
            UserSelectedModel.objects.filter(
                user=user, model_version__llm_model__provider_id=p_id
            ).values_list("model_version_id", flat=True)
        )
        if selected_ids:
            any_provider_has_selections = True
            q_filter |= models.Q(llm_model__provider_id=p_id, id__in=selected_ids)
        else:
            q_filter |= models.Q(llm_model__provider_id=p_id)

    if any_provider_has_selections:
        available_versions = available_versions.filter(q_filter)

    models_hidden = available_versions.count() < total_active_count

    providers_by_id: dict[int, dict] = {}
    for version in available_versions:
        provider = version.llm_model.provider
        if provider.id not in providers_by_id:
            providers_by_id[provider.id] = {
                "id": provider.id,
                "name": provider.name,
                "icon_path": provider.icon_path or "",
            }

    return list(providers_by_id.values()), available_versions, models_hidden


def resolve_user_model_and_key(
    user, version_id: int
) -> tuple[LLMModelVersion | None, LLMAPIKey | None, str | None]:
    """Validate that *user* can access *version_id* and return ``(version, api_key_obj, error)``."""
    _, available_versions, _ = get_user_available_models_and_providers(user)
    matching_version = next((v for v in available_versions if v.id == version_id), None)
    if matching_version is None:
        return None, None, "The selected model is not available for your account."

    try:
        api_key_obj = LLMAPIKey.objects.get(
            user=user,
            provider=matching_version.llm_model.provider,
            is_active=True,
        )
    except LLMAPIKey.DoesNotExist:
        return None, None, "No active API key found for the selected LLM provider."
    except Exception as exc:
        logger.exception("Failed to resolve API key for user %s and version %s: %s", user.id, version_id, exc)
        return None, None, "Unable to verify API key for the selected LLM provider."

    return matching_version, api_key_obj, None


def get_decrypted_api_key(user, provider: LLMProvider) -> str | None:
    """Return the plaintext API key for *user* and *provider*, or None if missing."""
    try:
        key_obj = LLMAPIKey.objects.get(user=user, provider=provider, is_active=True)
        return key_obj.api_key or None
    except LLMAPIKey.DoesNotExist:
        return None
    except Exception as exc:
        logger.exception("Error retrieving API key for user %s provider %s: %s", user.id, provider.id, exc)
        return None


def get_provider_selected_ids(user, provider: LLMProvider, all_versions: Iterable[LLMModelVersion]) -> set[int]:
    """Return the set of selected model version IDs for *provider* (defaults to all if none set)."""
    current = list(
        UserSelectedModel.objects.filter(
            user=user, model_version__llm_model__provider=provider
        ).values_list("model_version_id", flat=True)
    )
    if not current:
        return {v.id for v in all_versions}
    return set(current)


@transaction.atomic
def set_provider_selected_models(user, provider: LLMProvider, version_ids: Iterable[int | str]) -> None:
    """Replace *user*'s selected models for *provider* with valid *version_ids*."""
    valid_ids = set(
        LLMModelVersion.objects.filter(
            llm_model__provider=provider,
            is_active=True,
            llm_model__is_active=True,
        ).values_list("id", flat=True)
    )
    to_add_ids = [int(vid) for vid in version_ids if str(vid).isdigit() and int(vid) in valid_ids]

    UserSelectedModel.objects.filter(
        user=user, model_version__llm_model__provider=provider
    ).delete()

    if to_add_ids:
        UserSelectedModel.objects.bulk_create(
            [UserSelectedModel(user=user, model_version_id=vid) for vid in to_add_ids]
        )


@transaction.atomic
def soft_delete_api_key(user, key_id: int) -> LLMAPIKey:
    """Clear the encrypted key and deactivate an ``LLMAPIKey`` owned by *user*."""
    api_key = LLMAPIKey.objects.select_for_update().get(id=key_id, user=user)
    api_key.encrypted_key = ""
    api_key.is_active = False
    api_key.save(update_fields=["encrypted_key", "is_active"])
    return api_key
