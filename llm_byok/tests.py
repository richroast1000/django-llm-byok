from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from llm_byok.encryption import _get_legacy_fernet, decrypt_api_key, encrypt_api_key
from llm_byok.models import (
    LLMAPIKey,
    LLMModel,
    LLMModelVersion,
    LLMProvider,
    UserSelectedModel,
)
from llm_byok.services import (
    get_decrypted_api_key,
    get_user_api_keys,
    get_user_available_models_and_providers,
    resolve_user_model_and_key,
    set_provider_selected_models,
    soft_delete_api_key,
)

User = get_user_model()


class EncryptionTests(TestCase):
    def test_encrypt_and_decrypt_round_trip(self):
        token = encrypt_api_key("sk-test-secret-1234")
        self.assertTrue(token.startswith("v2:"))
        self.assertNotEqual(token, "sk-test-secret-1234")
        self.assertEqual(decrypt_api_key(token), "sk-test-secret-1234")

    def test_legacy_fernet_dual_read(self):
        legacy_token = _get_legacy_fernet().encrypt(b"sk-legacy-5678").decode("utf-8")
        self.assertFalse(legacy_token.startswith("v2:"))
        self.assertEqual(decrypt_api_key(legacy_token), "sk-legacy-5678")

    def test_decrypt_invalid_token_returns_empty_string(self):
        self.assertEqual(decrypt_api_key("not-a-valid-fernet-token"), "")
        self.assertEqual(decrypt_api_key("v2:not-valid-base64!"), "")


class BYOKServiceAndViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="alice", password="pw")
        self.other_user = User.objects.create_user(username="bob", password="pw")
        self.provider = LLMProvider.objects.create(
            name="OpenAI", api_setup_url="https://platform.openai.com/api-keys"
        )
        self.other_provider = LLMProvider.objects.create(
            name="Anthropic", api_setup_url="https://console.anthropic.com/"
        )
        self.model = LLMModel.objects.create(provider=self.provider, name="GPT-4o")
        self.v1 = LLMModelVersion.objects.create(
            llm_model=self.model, name="GPT-4o", identifier="gpt-4o", sort_index=1
        )
        self.v2 = LLMModelVersion.objects.create(
            llm_model=self.model, name="GPT-4o Mini", identifier="gpt-4o-mini", sort_index=2
        )
        self.other_model = LLMModel.objects.create(provider=self.other_provider, name="Claude")
        self.v_other = LLMModelVersion.objects.create(
            llm_model=self.other_model, name="Claude Sonnet", identifier="claude-sonnet", sort_index=1
        )

    def test_add_configure_and_delete_key_flow(self):
        self.client.force_login(self.user)

        # Add API key
        resp = self.client.post(
            reverse("llm_byok:add_api_key"),
            {"provider": self.provider.id, "api_key": "sk-live-9999"},
        )
        self.assertEqual(resp.status_code, 302)
        key = LLMAPIKey.objects.get(user=self.user, provider=self.provider, is_active=True)
        self.assertEqual(key.api_key, "sk-live-9999")

        # Without explicit selection, all active models for provider are available
        providers, versions, hidden = get_user_available_models_and_providers(self.user)
        self.assertEqual(len(providers), 1)
        self.assertEqual(list(versions), [self.v1, self.v2])
        self.assertFalse(hidden)

        # Configure provider without an active key returns 403
        self.client.force_login(self.other_user)
        resp_forbidden = self.client.get(
            reverse("llm_byok:configure_llm_provider", args=[self.provider.id])
        )
        self.assertEqual(resp_forbidden.status_code, 403)
        self.client.force_login(self.user)

        # Cross-provider model IDs are rejected by form validation
        resp_invalid = self.client.post(
            reverse("llm_byok:configure_llm_provider", args=[self.provider.id]),
            {"selected_models": [str(self.v1.id), str(self.v_other.id)]},
        )
        self.assertEqual(resp_invalid.status_code, 200)
        self.assertFalse(UserSelectedModel.objects.filter(user=self.user, model_version=self.v_other).exists())

        # Valid selection for this provider succeeds
        resp = self.client.post(
            reverse("llm_byok:configure_llm_provider", args=[self.provider.id]),
            {"selected_models": [str(self.v1.id)]},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            list(UserSelectedModel.objects.filter(user=self.user).values_list("model_version_id", flat=True)),
            [self.v1.id],
        )

        _, versions, hidden = get_user_available_models_and_providers(self.user)
        self.assertEqual(list(versions), [self.v1])
        self.assertTrue(hidden)

        # resolve_user_model_and_key allows v1, rejects v2
        v, k, err = resolve_user_model_and_key(self.user, self.v1.id)
        self.assertIsNone(err)
        self.assertEqual(v, self.v1)
        self.assertEqual(k.api_key, "sk-live-9999")

        v_bad, _, err_bad = resolve_user_model_and_key(self.user, self.v2.id)
        self.assertIsNone(v_bad)
        self.assertIsNotNone(err_bad)

        # Cross-user delete returns 404
        self.client.force_login(self.other_user)
        resp = self.client.post(reverse("llm_byok:delete_api_key", args=[key.id]))
        self.assertEqual(resp.status_code, 404)

        # Owner delete clears encrypted_key and deactivates
        self.client.force_login(self.user)
        resp = self.client.post(reverse("llm_byok:delete_api_key", args=[key.id]))
        self.assertEqual(resp.status_code, 302)
        key.refresh_from_db()
        self.assertFalse(key.is_active)
        self.assertEqual(key.encrypted_key, "")
        self.assertIsNone(get_decrypted_api_key(self.user, self.provider))

    def test_get_user_api_keys_counts(self):
        key = LLMAPIKey.objects.create(user=self.user, provider=self.provider, api_key="sk-12345678abcd")
        self.assertTrue(key.masked_key.endswith("abcd"))
        self.assertNotIn("12345678", key.masked_key)
        keys = get_user_api_keys(self.user)
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0].selected_count, 2)
        self.assertEqual(keys[0].total_count, 2)

        set_provider_selected_models(self.user, self.provider, [self.v1.id])
        keys = get_user_api_keys(self.user)
        self.assertEqual(keys[0].selected_count, 1)
        self.assertEqual(keys[0].total_count, 2)

    @patch("llm_byok.management.commands.sync_llm_models.requests.get")
    def test_sync_llm_models_add_and_deactivate(self, mock_get):
        LLMAPIKey.objects.create(user=self.user, provider=self.provider, api_key="sk-sync")
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"data": [{"id": "gpt-4o"}, {"id": "gpt-5"}]}
        mock_resp.raise_for_status.return_value = None
        mock_get.return_value = mock_resp

        call_command(
            "sync_llm_models",
            provider="OpenAI",
            add_new=True,
            deactivate_missing=True,
        )
        self.v2.refresh_from_db()
        self.assertFalse(self.v2.is_active)
        self.assertTrue(LLMModelVersion.objects.filter(identifier="gpt-5", is_active=True).exists())
