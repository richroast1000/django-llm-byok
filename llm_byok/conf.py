"""Configuration helpers for django-llm-byok."""
from django.conf import settings


def get_base_template() -> str:
    """Return the base template extended by llm_byok pages."""
    return getattr(settings, "BYOK_BASE_TEMPLATE", "llm_byok/base.html")


def get_settings_url_name() -> str:
    """Return the URL name used when redirecting back to settings."""
    return getattr(settings, "BYOK_SETTINGS_URL_NAME", "llm_byok:api_key_list")
