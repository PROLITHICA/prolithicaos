"""Django settings for Prolithica OS."""
from datetime import timedelta
from pathlib import Path
import os
import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get(
    "PROLITHICA_SECRET_KEY", "dev-only-4b1c9f2e7a6d5c8b3e0f1a2d4c6b8e9f"
)
DEBUG = os.environ.get("PROLITHICA_DEBUG", "1") == "1"

# The API is reached over the local network as well as from this machine.
ALLOWED_HOSTS = os.environ.get("PROLITHICA_ALLOWED_HOSTS", "*").split(",")

# Browsers on other devices post from http://<lan-ip>:4200.
# Render terminates HTTPS in front of the app; trust its header so absolute
# links (such as calendar feed addresses) are built as https://.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

CSRF_TRUSTED_ORIGINS = [
    origin
    for origin in os.environ.get("PROLITHICA_TRUSTED_ORIGINS", "").split(",")
    if origin
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "corsheaders",
    "django_filters",
    "apps.core",
    "apps.accounts",
    "apps.workforce",
    "apps.crm",
    "apps.delivery",
    "apps.finance",
    "apps.knowledge",
    "apps.secretariat",
    "apps.documents",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.CurrentUserMiddleware",
]

ROOT_URLCONF = "prolithica.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "prolithica.wsgi.application"

_db_url = os.environ.get("DATABASE_URL")
if _db_url:
    DATABASES = {"default": dj_database_url.parse(_db_url, conn_max_age=600)}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "en-ke"
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DATETIME_FORMAT": "%Y-%m-%dT%H:%M:%S%z",
    # Only views that opt in with ``throttle_scope`` are rate limited.
    "DEFAULT_THROTTLE_RATES": {
        "access_request": os.environ.get("PROLITHICA_ACCESS_REQUEST_RATE", "5/hour"),
        "account_setup": "20/hour",
    },
}

SIMPLE_JWT = {
    "CHECK_REVOKE_TOKEN": True,
    "ACCESS_TOKEN_LIFETIME": timedelta(hours=8),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": False,
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

_cors_origins = os.environ.get("PROLITHICA_CORS_ORIGINS", "")
if _cors_origins:
    CORS_ALLOWED_ORIGINS = [o for o in _cors_origins.split(",") if o]
    CORS_ALLOW_ALL_ORIGINS = False
else:
    CORS_ALLOW_ALL_ORIGINS = True  # dev only
CORS_ALLOW_CREDENTIALS = True

# The single default password used for every seeded account.
SEED_PASSWORD = "12428newton"
DIRECTOR_EMAIL = "newtvnbrian@gmail.com"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}

# ── Onboarding ─────────────────────────────────────────────────────────────
# New starters request access from the sign-in page; each request is emailed
# here and waits for a CEO to approve it.
ONBOARDING_ADMIN_EMAIL = os.environ.get("PROLITHICA_ONBOARDING_EMAIL", "admin@prolithica.com")
# Public address of the app, used to build review and set-password links.
APP_URL = os.environ.get("PROLITHICA_APP_URL", "https://www.prolithica.com/system").rstrip("/")
# A set-password link stays valid for this long, then the CEO issues a new one.
PASSWORD_RESET_TIMEOUT = 7 * 24 * 60 * 60

# Mail goes to the console log until SMTP is configured, so nothing is lost and
# nothing fails while the mailbox is being set up.
DEFAULT_FROM_EMAIL = os.environ.get("PROLITHICA_FROM_EMAIL", "Prolithica OS <no-reply@prolithica.com>")
EMAIL_HOST = os.environ.get("PROLITHICA_EMAIL_HOST", "")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.environ.get("PROLITHICA_EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("PROLITHICA_EMAIL_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("PROLITHICA_EMAIL_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("PROLITHICA_EMAIL_TLS", "1") == "1"
    EMAIL_TIMEOUT = 15
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
