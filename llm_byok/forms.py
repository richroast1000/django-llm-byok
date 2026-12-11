from django import forms

from .models import LLMAPIKey, LLMModelVersion, LLMProvider


class LLMAPIKeyForm(forms.ModelForm):
    api_key = forms.CharField(
        widget=forms.TextInput(attrs={"placeholder": "Enter your API key"})
    )

    class Meta:
        model = LLMAPIKey
        fields = ["provider"]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["provider"].queryset = LLMProvider.objects.filter(is_active=True).order_by("name")

    def save(self, commit: bool = True) -> LLMAPIKey:
        instance = super().save(commit=False)
        instance.api_key = self.cleaned_data["api_key"]
        if commit:
            instance.save()
        return instance


class ConfigureProviderModelsForm(forms.Form):
    selected_models = forms.ModelMultipleChoiceField(
        queryset=LLMModelVersion.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, provider: LLMProvider, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["selected_models"].queryset = (
            LLMModelVersion.objects.filter(
                llm_model__provider=provider,
                is_active=True,
                llm_model__is_active=True,
            )
            .select_related("llm_model")
            .order_by("sort_index")
        )
