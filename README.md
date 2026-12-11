# django-llm-byok

A reusable Django app for **Bring Your Own Key (BYOK)** LLM management:
- **Encrypted API Key Storage:** `AES-256-GCM` (`v2:` versioned format) at rest with automatic dual-read support for legacy Fernet (`gAAAAA...`) tokens.
- **Provider & Model Catalog:** `LLMProvider`, `LLMModel`, `LLMModelVersion`, and `LLMProviderDefaultModel`.
- **Per-User Model Configuration:** `UserSelectedModel` allows each user to enable/disable specific models per provider (defaulting to all active models when none are explicitly selected).
- **Service Layer:** Clean helpers to list a user's available models and resolve/decrypt API keys before making LLM calls.
- **Model Sync Command:** `sync_llm_models` management command to discover new model identifiers from OpenAI, Google, Anthropic, and Mistral APIs and flag/deactivate retired ones.
- **UI-Agnostic Core + Optional Tailwind Pack:** Unstyled semantic HTML templates by default, plus an opt-in `llm_byok.contrib.tailwind` template pack.

---

## 1. Installation

```bash
# From GitHub (recommended for deployments / requirements.txt)
pip install "django-llm-byok @ git+https://github.com/richroast1000/django-llm-byok.git@v0.1.0"

# Or locally in editable mode during development
pip install -e /path/to/django-llm-byok

# Include optional LangChain client factory support
pip install "django-llm-byok[langchain] @ git+https://github.com/richroast1000/django-llm-byok.git@v0.1.0"
```

---

## 2. Generate Encryption Credentials

API keys are encrypted before being stored in the database using `AES-256-GCM`. You **must** generate and configure a dedicated encryption key in every environment (`.env`, CI secrets, production environment variables)—never commit it to source control.

Generate a 32-byte (256-bit) base64url-encoded key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Add the generated value to your environment (`.env`) or `settings.py`:

```env
BYOK_ENCRYPTION_KEY=your-generated-44-char-base64url-key=
```

> **Note:** `django-llm-byok` checks `settings.BYOK_ENCRYPTION_KEY`, then `settings.FIELD_ENCRYPTION_KEY`, then the `FIELD_ENCRYPTION_KEY` environment variable. If none is set, it falls back to a key derived from `SECRET_KEY` via HKDF-SHA256 (suitable only for local development/testing—rotating `SECRET_KEY` without an explicit `BYOK_ENCRYPTION_KEY` will make stored keys unreadable).

### Upgrading Legacy Fernet Keys (Existing Deployments)
If you are migrating from legacy Fernet-encrypted keys (`gAAAAA...`) using the same `FIELD_ENCRYPTION_KEY`, `decrypt_api_key()` reads both legacy Fernet and `v2:` `AES-256-GCM` automatically. New saves use `v2:` automatically, or you can eagerly re-encrypt all active rows in `python manage.py shell`:

```python
from llm_byok.models import LLMAPIKey

for key in LLMAPIKey.objects.filter(is_active=True):
    if key.encrypted_key and not key.encrypted_key.startswith("v2:"):
        key.api_key = key.api_key
        key.save(update_fields=["encrypted_key"])
```

---

## 3. Django Configuration

### `settings.py`

Add `llm_byok` to `INSTALLED_APPS`. If you want the pre-built standard Tailwind CSS templates, place `llm_byok.contrib.tailwind` **before** `llm_byok`:

```python
import os

INSTALLED_APPS = [
    # ...
    "llm_byok.contrib.tailwind",  # Optional: omit for unstyled HTML or custom project overrides
    "llm_byok",
]

# Encryption key (recommended: load from environment)
BYOK_ENCRYPTION_KEY = os.getenv("BYOK_ENCRYPTION_KEY", "").strip()

# Optional template & redirect customization
BYOK_BASE_TEMPLATE = "base.html"              # Default: "llm_byok/base.html"
BYOK_SETTINGS_URL_NAME = "llm_byok:api_key_list"  # Default: "llm_byok:api_key_list"
```

To override any template with your project's own branding, create matching paths under your app's `templates/llm_byok/` directory (ensuring your app is listed **before** `llm_byok` in `INSTALLED_APPS`):
- `llm_byok/api_key_list.html`
- `llm_byok/add_api_key.html`
- `llm_byok/configure_llm_provider.html`
- `llm_byok/components/_provider_keys_card.html` (can also be `{% include %}`d inside an existing settings page)

### `urls.py`

```python
from django.urls import include, path

urlpatterns = [
    # ...
    path("", include("llm_byok.urls")),
]
```

This exposes:
- `settings/` (`llm_byok:api_key_list`)
- `settings/add-api-key/` (`llm_byok:add_api_key`)
- `settings/delete-api-key/<int:key_id>/` (`llm_byok:delete_api_key`)
- `settings/configure-llm-provider/<int:provider_id>/` (`llm_byok:configure_llm_provider`)
- `api/model-versions/` (`llm_byok:get_model_versions`)

### Run Migrations

```bash
python manage.py migrate
```

---

## 4. Seed Providers & Sync Models

1. Create `LLMProvider`, `LLMModel`, and `LLMModelVersion` records via Django Admin (or a data migration/fixture).
2. Keep model identifiers up to date with live provider APIs using `sync_llm_models`:

```bash
# Preview new and missing/retired models without modifying the database
python manage.py sync_llm_models --dry-run

# Sync a specific provider using an explicit key or env var (OPENAI_API_KEY, GOOGLE_API_KEY, ANTHROPIC_API_KEY, MISTRAL_API_KEY)
python manage.py sync_llm_models --provider OpenAI --add-new --deactivate-missing
```

---

## 5. Using the Service Layer in Your App

```python
from llm_byok.services import (
    get_decrypted_api_key,
    get_user_available_models_and_providers,
    resolve_user_model_and_key,
)

# 1. List providers & enabled model versions for the current user
providers, available_versions, models_hidden = get_user_available_models_and_providers(request.user)

# 2. Validate model access and fetch the user's active API key before an LLM call
version, api_key_obj, error = resolve_user_model_and_key(request.user, version_id)
if error:
    raise ValueError(error)

plaintext_key = api_key_obj.api_key

# 3. Optional: instantiate a LangChain chat model (requires django-llm-byok[langchain])
from llm_byok.langchain import get_llm

llm = get_llm(version, plaintext_key)
```

---

## 6. Running Tests

```bash
python manage.py test llm_byok
```
