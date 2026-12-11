"""Management command to sync LLMModelVersion records with live provider APIs."""
import logging
import os

from typing import Callable

import requests
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from llm_byok.models import LLMAPIKey, LLMModel, LLMModelVersion, LLMProvider

logger = logging.getLogger(__name__)


def fetch_openai_models(api_key: str) -> list[str]:
    resp = requests.get(
        "https://api.openai.com/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=15,
    )
    resp.raise_for_status()
    return sorted({m["id"] for m in resp.json().get("data", []) if "id" in m})


def fetch_google_models(api_key: str) -> list[str]:
    resp = requests.get(
        f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}",
        timeout=15,
    )
    resp.raise_for_status()
    return sorted(
        {
            m["name"].replace("models/", "")
            for m in resp.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
        }
    )


def fetch_anthropic_models(api_key: str) -> list[str]:
    resp = requests.get(
        "https://api.anthropic.com/v1/models",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        timeout=15,
    )
    resp.raise_for_status()
    return sorted({m["id"] for m in resp.json().get("data", []) if "id" in m})


def fetch_mistral_models(api_key: str) -> list[str]:
    resp = requests.get(
        "https://api.mistral.ai/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=15,
    )
    resp.raise_for_status()
    return sorted({m["id"] for m in resp.json().get("data", []) if "id" in m})


PROVIDER_FETCHERS = {
    "openai": fetch_openai_models,
    "open ai": fetch_openai_models,
    "google": fetch_google_models,
    "anthropic": fetch_anthropic_models,
    "mistral": fetch_mistral_models,
}


def _resolve_fetcher(provider_name: str) -> Callable[[str], list[str]] | None:
    lowered = provider_name.lower()
    for key, fn in PROVIDER_FETCHERS.items():
        if key in lowered:
            return fn
    return None


def _resolve_api_key(provider: LLMProvider, explicit_key: str | None) -> str | None:
    if explicit_key:
        return explicit_key
    env_map = {
        "openai": "OPENAI_API_KEY",
        "open ai": "OPENAI_API_KEY",
        "google": "GOOGLE_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "mistral": "MISTRAL_API_KEY",
    }
    lowered = provider.name.lower()
    for key, env_var in env_map.items():
        if key in lowered and os.environ.get(env_var):
            return os.environ[env_var]
    db_key = LLMAPIKey.objects.filter(provider=provider, is_active=True).first()
    if db_key and db_key.api_key:
        return db_key.api_key
    return None


class Command(BaseCommand):
    help = "Sync available LLM model identifiers from provider APIs."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--provider", type=str, help="Filter to a single provider name (substring match).")
        parser.add_argument("--api-key", type=str, help="Explicit API key to use (when --provider is set).")
        parser.add_argument("--add-new", action="store_true", help="Create LLMModelVersion records for new IDs.")
        parser.add_argument(
            "--deactivate-missing",
            action="store_true",
            help="Mark active LLMModelVersion records missing from the provider API as is_active=False.",
        )
        parser.add_argument("--dry-run", action="store_true", help="Report changes without modifying the database.")

    def handle(self, *args, **options) -> None:
        providers = LLMProvider.objects.filter(is_active=True).order_by("name")
        if options.get("provider"):
            providers = providers.filter(name__icontains=options["provider"])

        if not providers.exists():
            raise CommandError("No matching active LLMProvider records found.")

        dry_run: bool = options["dry_run"]
        add_new: bool = options["add_new"]
        deactivate_missing: bool = options["deactivate_missing"]

        for provider in providers:
            fetcher = _resolve_fetcher(provider.name)
            if not fetcher:
                self.stdout.write(self.style.WARNING(f"Skipping {provider.name}: no fetcher implemented."))
                continue

            api_key = _resolve_api_key(provider, options.get("api_key"))
            if not api_key:
                self.stdout.write(self.style.WARNING(f"Skipping {provider.name}: no API key available."))
                continue

            try:
                live_ids = set(fetcher(api_key))
            except Exception as exc:
                logger.exception("Failed fetching models for %s: %s", provider.name, exc)
                self.stdout.write(self.style.ERROR(f"{provider.name}: fetch failed ({exc})"))
                continue

            existing_versions = LLMModelVersion.objects.filter(llm_model__provider=provider)
            existing_by_id = {v.identifier: v for v in existing_versions}

            new_ids = sorted(live_ids - set(existing_by_id.keys()))
            missing_active = [v for ident, v in existing_by_id.items() if v.is_active and ident not in live_ids]

            self.stdout.write(
                f"[{provider.name}] live={len(live_ids)} new={len(new_ids)} missing_active={len(missing_active)}"
            )
            for ident in new_ids[:20]:
                self.stdout.write(f"  + NEW: {ident}")
            if len(new_ids) > 20:
                self.stdout.write(f"  ... and {len(new_ids) - 20} more")
            for v in missing_active:
                self.stdout.write(f"  - MISSING: {v.identifier} (id={v.id})")

            if dry_run:
                continue

            with transaction.atomic():
                if add_new and new_ids:
                    default_model, _ = LLMModel.objects.get_or_create(
                        provider=provider,
                        name=f"{provider.name} Discovered",
                        defaults={"is_active": True},
                    )
                    for ident in new_ids:
                        LLMModelVersion.objects.create(
                            llm_model=default_model,
                            name=ident,
                            identifier=ident,
                            is_active=True,
                        )
                if deactivate_missing and missing_active:
                    LLMModelVersion.objects.filter(id__in=[v.id for v in missing_active]).update(is_active=False)
