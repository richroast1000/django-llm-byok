"""Standalone test runner for django-llm-byok (no host project required)."""
import os
import sys

from cryptography.fernet import Fernet

import django
from django.conf import settings
from django.test.utils import get_runner
from django.urls import include, path


def main() -> None:
    if not settings.configured:
        settings.configure(
            SECRET_KEY="django-llm-byok-test-secret-key-not-for-production",
            BYOK_ENCRYPTION_KEY=os.environ.get("BYOK_ENCRYPTION_KEY") or Fernet.generate_key().decode(),
            DEBUG=False,
            DATABASES={
                "default": {
                    "ENGINE": "django.db.backends.sqlite3",
                    "NAME": ":memory:",
                }
            },
            INSTALLED_APPS=[
                "django.contrib.auth",
                "django.contrib.contenttypes",
                "django.contrib.sessions",
                "llm_byok",
            ],
            MIDDLEWARE=[
                "django.contrib.sessions.middleware.SessionMiddleware",
                "django.contrib.auth.middleware.AuthenticationMiddleware",
            ],
            ROOT_URLCONF=__name__,
            TEMPLATES=[
                {
                    "BACKEND": "django.template.backends.django.DjangoTemplates",
                    "APP_DIRS": True,
                    "OPTIONS": {
                        "context_processors": [
                            "django.template.context_processors.request",
                            "django.contrib.auth.context_processors.auth",
                        ],
                    },
                }
            ],
            STATIC_URL="/static/",
            DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        )

    django.setup()
    globals()["urlpatterns"] = [path("", include("llm_byok.urls"))]
    TestRunner = get_runner(settings)
    test_runner = TestRunner(verbosity=2)
    failures = test_runner.run_tests(["llm_byok"])
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
