from django.contrib import admin

from .models import (
    LLMAPIKey,
    LLMModel,
    LLMModelVersion,
    LLMProvider,
    LLMProviderDefaultModel,
    UserSelectedModel,
)


@admin.register(LLMProvider)
class LLMProviderAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active")


@admin.register(LLMModel)
class LLMModelAdmin(admin.ModelAdmin):
    list_display = ("name", "provider", "is_active")
    list_filter = ("provider", "is_active")


@admin.register(LLMModelVersion)
class LLMModelVersionAdmin(admin.ModelAdmin):
    list_display = ("name", "llm_model", "identifier", "is_active")
    list_filter = ("llm_model__provider", "llm_model", "is_active")
    search_fields = ("name", "identifier")


@admin.register(LLMProviderDefaultModel)
class LLMProviderDefaultModelAdmin(admin.ModelAdmin):
    list_display = ("provider", "version")


@admin.register(LLMAPIKey)
class LLMAPIKeyAdmin(admin.ModelAdmin):
    list_display = ("user", "provider", "is_active", "created_at")
    list_filter = ("provider", "is_active")


@admin.register(UserSelectedModel)
class UserSelectedModelAdmin(admin.ModelAdmin):
    list_display = ("user", "model_version", "created_at")
    list_filter = ("model_version__llm_model__provider",)
