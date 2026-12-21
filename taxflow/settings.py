"""TaxFlow Django settings; production is fail-closed unless configured."""
import os
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qsl
from django.core.exceptions import ImproperlyConfigured
BASE_DIR=Path(__file__).resolve().parent.parent
DEBUG=os.environ.get("TAXFLOW_DEBUG","0")=="1"
SECRET_KEY=os.environ.get("DJANGO_SECRET_KEY","")
if not SECRET_KEY:
    if not DEBUG: raise ImproperlyConfigured("Set DJANGO_SECRET_KEY (or TAXFLOW_DEBUG=1 for local development)")
    SECRET_KEY="local-development-only-not-for-production"
ALLOWED_HOSTS=[h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS","127.0.0.1,localhost").split(",") if h.strip()]
if not DEBUG and (len(SECRET_KEY)<50 or SECRET_KEY.startswith("local-development") or SECRET_KEY.startswith("replace-with")): raise ImproperlyConfigured("Use a unique DJANGO_SECRET_KEY of at least 50 characters in production.")
if not DEBUG and ("*" in ALLOWED_HOSTS or not ALLOWED_HOSTS): raise ImproperlyConfigured("Configure explicit DJANGO_ALLOWED_HOSTS.")
CSRF_TRUSTED_ORIGINS=[x for x in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS","").split(",") if x]
ROOT_URLCONF="taxflow.urls"
WSGI_APPLICATION="taxflow.wsgi.application"
INSTALLED_APPS=["django.contrib.auth","django.contrib.contenttypes","django.contrib.sessions","django.contrib.staticfiles","rest_framework","taxflow_core"]
MIDDLEWARE=["django.middleware.security.SecurityMiddleware","taxflow.middleware.SecurityHeaders","whitenoise.middleware.WhiteNoiseMiddleware","django.contrib.sessions.middleware.SessionMiddleware","django.middleware.common.CommonMiddleware","django.middleware.csrf.CsrfViewMiddleware","django.contrib.auth.middleware.AuthenticationMiddleware","django.middleware.clickjacking.XFrameOptionsMiddleware"]
TEMPLATES=[{"BACKEND":"django.template.backends.django.DjangoTemplates","APP_DIRS":True,"OPTIONS":{"context_processors":["django.template.context_processors.request","django.contrib.auth.context_processors.auth"]}}]
DB_URL=os.environ.get("DATABASE_URL")
if DB_URL:
    db=urlparse(DB_URL)
    if db.scheme not in ("postgres","postgresql"): raise ImproperlyConfigured("DATABASE_URL must be PostgreSQL")
    DATABASES={"default":{"ENGINE":"django.db.backends.postgresql","NAME":unquote(db.path.lstrip("/")),"USER":unquote(db.username or ""),"PASSWORD":unquote(db.password or ""),"HOST":db.hostname or "","PORT":db.port or 5432,"OPTIONS":dict(parse_qsl(db.query))}}
else:
    if not DEBUG and os.environ.get("TAXFLOW_ALLOW_SQLITE","0")!="1":raise ImproperlyConfigured("DATABASE_URL is required for production; SQLite is for local evaluation.")
    DATABASES={"default":{"ENGINE":"django.db.backends.sqlite3","NAME":os.environ.get("TAXFLOW_AUTH_DB",BASE_DIR/"auth.sqlite3")}}
REST_FRAMEWORK={"URL_FORMAT_OVERRIDE":None,"DEFAULT_AUTHENTICATION_CLASSES":["rest_framework.authentication.SessionAuthentication"],"DEFAULT_PERMISSION_CLASSES":["rest_framework.permissions.IsAuthenticated"],"DEFAULT_RENDERER_CLASSES":["rest_framework.renderers.JSONRenderer"],"DEFAULT_PARSER_CLASSES":["rest_framework.parsers.JSONParser"]}
TIME_ZONE="Africa/Kampala"
USE_TZ=True
DEFAULT_AUTO_FIELD="django.db.models.BigAutoField"
STATIC_URL="/assets/"
STATIC_ROOT=BASE_DIR/"collected_assets"
FRONTEND_DIST=BASE_DIR/"frontend"/"dist"
STATICFILES_DIRS=[FRONTEND_DIST/"assets"] if (FRONTEND_DIST/"assets").is_dir() else []
SESSION_COOKIE_HTTPONLY=True
SESSION_COOKIE_SECURE=not DEBUG
CSRF_COOKIE_SECURE=not DEBUG
SECURE_SSL_REDIRECT=os.environ.get("TAXFLOW_HTTPS","0" if DEBUG else "1")=="1"
SECURE_REDIRECT_EXEMPT=[r"^health/(live|ready)$"]
SECURE_HSTS_SECONDS=int(os.environ.get("TAXFLOW_HSTS_SECONDS","0" if DEBUG else "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS=False
SECURE_HSTS_PRELOAD=False
SECURE_REFERRER_POLICY="same-origin"
SESSION_COOKIE_SAMESITE="Lax"
CSRF_COOKIE_SAMESITE="Lax"
SESSION_COOKIE_AGE=8*60*60
SESSION_EXPIRE_AT_BROWSER_CLOSE=True
DATA_UPLOAD_MAX_MEMORY_SIZE=1024*1024
X_FRAME_OPTIONS="DENY"
SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO","https") if os.environ.get("TAXFLOW_TRUST_PROXY")=="1" else None
AUTH_PASSWORD_VALIDATORS=[{"NAME":"django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},{"NAME":"django.contrib.auth.password_validation.MinimumLengthValidator","OPTIONS":{"min_length":12}},{"NAME":"django.contrib.auth.password_validation.CommonPasswordValidator"},{"NAME":"django.contrib.auth.password_validation.NumericPasswordValidator"}]

STORAGES={"default":{"BACKEND":"django.core.files.storage.FileSystemStorage"},"staticfiles":{"BACKEND":"whitenoise.storage.CompressedStaticFilesStorage"}}
