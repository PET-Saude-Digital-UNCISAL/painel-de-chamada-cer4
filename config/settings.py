from pathlib import Path
import os
from urllib.parse import parse_qsl, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# Carrega as variáveis de ambiente do arquivo .env
load_dotenv(override=False)

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv('SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.getenv('DEBUG', 'False') == 'True'

# A chave assina sessoes e CSRF: sem ela, ou com uma chave de exemplo, qualquer
# um forja sessao. Em desenvolvimento so exige que exista.
if not SECRET_KEY:
    raise ImproperlyConfigured(
        'SECRET_KEY nao configurada. Gere uma com: '
        'python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"'
    )
if not DEBUG and (SECRET_KEY.startswith('django-insecure-') or len(SECRET_KEY) < 32):
    raise ImproperlyConfigured('SECRET_KEY insegura para producao: use uma chave aleatoria com 32+ caracteres.')

# Limite de tentativas de login (core/services/limite_login.py).
LOGIN_MAX_FALHAS_POR_CPF = int(os.getenv('LOGIN_MAX_FALHAS_POR_CPF', '5'))
LOGIN_MAX_FALHAS_POR_IP = int(os.getenv('LOGIN_MAX_FALHAS_POR_IP', '20'))
LOGIN_JANELA_SEGUNDOS = int(os.getenv('LOGIN_JANELA_SEGUNDOS', str(15 * 60)))
# Quantos proxies confiaveis ficam na frente do app (Render = 1). Define qual
# entrada do X-Forwarded-For e o IP real do cliente; 0 usa o REMOTE_ADDR.
NUM_PROXIES_CONFIAVEIS = int(os.getenv('NUM_PROXIES_CONFIAVEIS', '0' if DEBUG else '1'))

# Fase de testes: exibe atalhos de login (usuario/senha) na tela de login.
# Desligado por padrao; NUNCA ligar em ambiente com dados reais.
SHOW_TEST_LOGINS = os.getenv('SHOW_TEST_LOGINS', 'False') == 'True'

# Sessao e CSRF so trafegam por HTTPS fora do modo DEBUG (recomendacao do
# `manage.py check --deploy`). No Render o TLS termina no proxy, que informa o
# protocolo original pelo header X-Forwarded-Proto.
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

allowed_hosts_env = os.getenv('ALLOWED_HOSTS', os.getenv('ALLOWED_HOST', '127.0.0.1,localhost'))
ALLOWED_HOSTS = [host.strip() for host in allowed_hosts_env.split(',') if host.strip()]

render_host = os.getenv('RENDER_EXTERNAL_HOSTNAME')
if render_host:
    ALLOWED_HOSTS.append(render_host)

render_origin = os.getenv('RENDER_EXTERNAL_URL')
if render_origin:
    CSRF_TRUSTED_ORIGINS = [render_origin]


# Application definition

INSTALLED_APPS = [
    'daphne',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'channels',
    'rest_framework',
    'core',
    'apps.mobile',
    'apps.system',
    'apps.display',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # Depois do SessionMiddleware: le staff_usuario_id pra auditoria.
    'apps.core_domain.auditoria.middleware.AtorAtualMiddleware',
    # Prende quem usa senha provisoria na troca de senha (le a sessao).
    'core.middleware.TrocaSenhaObrigatoriaMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

redis_url = os.getenv('REDIS_URL')
if redis_url:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [redis_url],
            },
        },
    }
else:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        },
    }


# Database
# https://docs.djangoproject.com/en/6.0/ref/settings/#databases

database_url = os.getenv('DATABASE_URL')
if database_url:
    parsed_database_url = urlparse(database_url)
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': unquote(parsed_database_url.path.lstrip('/')),
            'USER': unquote(parsed_database_url.username or ''),
            'PASSWORD': unquote(parsed_database_url.password or ''),
            'HOST': parsed_database_url.hostname or '',
            'PORT': str(parsed_database_url.port or 5432),
            'OPTIONS': dict(parse_qsl(parsed_database_url.query)),
        }
    }
else:
    if os.getenv('RENDER') or os.getenv('RENDER_SERVICE_ID') or os.getenv('RENDER_EXTERNAL_HOSTNAME'):
        raise ImproperlyConfigured('DATABASE_URL must be configured with the Render PostgreSQL internal URL.')
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME'),
            'USER': os.getenv('DB_USER'),
            'PASSWORD': os.getenv('DB_PASSWORD'),
            'HOST': os.getenv('DB_HOST'),
            'PORT': os.getenv('DB_PORT'),
        }
    }


# Password validation
# https://docs.djangoproject.com/en/6.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/6.0/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'America/Maceio'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.0/howto/static-files/

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
    },
}

# Integração com sistema externo (Dias Conectado / módulo de atendimentos)
INTEGRADOR_BASE_URL = os.getenv('INTEGRADOR_BASE_URL', '')
INTEGRADOR_TOKEN = os.getenv('INTEGRADOR_TOKEN', '')

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework.authentication.SessionAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.AllowAny',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 50,
}
