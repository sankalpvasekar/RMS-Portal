import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', 'development-only-change-me')
DEBUG = os.getenv('DJANGO_DEBUG', '1') == '1'
ALLOWED_HOSTS = os.getenv('DJANGO_ALLOWED_HOSTS', '*').split(',')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'home',
    'colleges.shivaji_polytechnic_college.apps.ShivajiPolytechnicCollegeConfig',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'home.middleware.CollegeTenantMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]
DATABASES = {
    'default': {
        'ENGINE': os.getenv('CENTRAL_DB_ENGINE', 'django.db.backends.sqlite3'),
        'NAME': os.getenv('CENTRAL_DB_NAME', str(BASE_DIR / 'home' / 'central.sqlite3')),
        'USER': os.getenv('CENTRAL_DB_USER', ''),
        'PASSWORD': os.getenv('CENTRAL_DB_PASSWORD', ''),
        'HOST': os.getenv('CENTRAL_DB_HOST', ''),
        'PORT': os.getenv('CENTRAL_DB_PORT', ''),
        'OPTIONS': {
            'timeout': 30.0,
        },
    },
    'college_001': {
        'ENGINE': os.getenv('COLLEGE_001_DB_ENGINE', 'django.db.backends.sqlite3'),
        'NAME': os.getenv('COLLEGE_001_DB_NAME', str(BASE_DIR / 'colleges' / 'shivaji_polytechnic_college' / 'college_001.sqlite3')),
        'USER': os.getenv('COLLEGE_001_DB_USER', ''),
        'PASSWORD': os.getenv('COLLEGE_001_DB_PASSWORD', ''),
        'HOST': os.getenv('COLLEGE_001_DB_HOST', ''),
        'PORT': os.getenv('COLLEGE_001_DB_PORT', ''),
        'OPTIONS': {
            'timeout': 30.0,
        },
    },
}
DATABASE_ROUTERS = ['config.database_router.CollegeDatabaseRouter']
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'colleges' / 'shivaji_polytechnic_college' / 'static']
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Caching & Concurrent Session Storage
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'rise-lms-cache',
    }
}
SESSION_ENGINE = 'django.contrib.sessions.backends.cached_db'

# Security Hardening
LOGIN_URL = '/login/'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 28800  # 8 hours
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True
