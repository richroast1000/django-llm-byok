from django.conf import settings
from django.db import models

from .encryption import decrypt_api_key, encrypt_api_key


class LLMProvider(models.Model):
    name = models.CharField(max_length=100)
    api_setup_url = models.URLField()
    is_active = models.BooleanField(default=True)
    icon_path = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = "byok_providers"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class LLMModel(models.Model):
    provider = models.ForeignKey(LLMProvider, on_delete=models.CASCADE, related_name="models")
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "byok_models"

    def __str__(self) -> str:
        return f"{self.provider.name} - {self.name}"


class LLMModelVersion(models.Model):
    llm_model = models.ForeignKey(LLMModel, on_delete=models.CASCADE, related_name="versions")
    name = models.CharField(max_length=100)
    identifier = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    supports_image_generation = models.BooleanField(default=False)
    sort_index = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = "byok_model_versions"
        ordering = ["sort_index"]

    def __str__(self) -> str:
        return f"{self.name} ({self.identifier})"

    @property
    def latest_cutoff_date(self):
        """Returns the most recent cutoff date for this model version, if any."""
        if hasattr(self, "cutoff_dates"):
            cutoff = self.cutoff_dates.order_by("-cutoff_date").first()
            return cutoff.cutoff_date if cutoff else None
        return None


class LLMProviderDefaultModel(models.Model):
    provider = models.OneToOneField(LLMProvider, on_delete=models.CASCADE, related_name="default_model")
    version = models.ForeignKey(LLMModelVersion, on_delete=models.CASCADE, related_name="provider_defaults")

    class Meta:
        db_table = "byok_provider_default_models"

    def __str__(self) -> str:
        return f"{self.version.name}"


class LLMAPIKey(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_keys")
    provider = models.ForeignKey(LLMProvider, on_delete=models.CASCADE, related_name="api_keys")
    encrypted_key = models.CharField(max_length=512)
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "byok_api_keys"

    def __str__(self) -> str:
        identifier = getattr(self.user, "email", None) or str(self.user)
        return f"{identifier} - {self.provider.name}"

    @property
    def api_key(self) -> str:
        if not self.encrypted_key:
            return ""
        return decrypt_api_key(self.encrypted_key)

    @property
    def masked_key(self) -> str:
        """Return a masked representation of the API key safe for UI display."""
        plaintext = self.api_key
        if not plaintext:
            return ""
        if len(plaintext) <= 4:
            return "* " * len(plaintext)
        return f"{'* ' * 12}{plaintext[-4:]}"

    @api_key.setter
    def api_key(self, value: str) -> None:
        if value:
            self.encrypted_key = encrypt_api_key(value)
        else:
            self.encrypted_key = ""


class UserSelectedModel(models.Model):
    """Stores per-user model version selections independent of host UserProfile."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="byok_selected_models")
    model_version = models.ForeignKey(
        LLMModelVersion, on_delete=models.CASCADE, related_name="selected_by_users"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "byok_user_selected_models"
        unique_together = ("user", "model_version")

    def __str__(self) -> str:
        return f"{self.user} -> {self.model_version}"
