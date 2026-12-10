"""
Centralized configuration — loads from .env file if present.
"""
import base64
import os
import secrets

_ENV_PATH = os.path.join(os.path.dirname(__file__), '.env')

# Values that have shipped in source or the sample env file.
# A running system must not keep using them.
_PUBLISHED_SECRET_KEYS = {
    '',
    'sa-homeaffairs-2026-securekey-asy',
    'sa-homeaffairs-2026-change-this-in-production',
    'change-me',
    'secret',
    'dev',
}


def _unquote(val):
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        val = val[1:-1]
    return val


def _load_env_file():
    """Load .env without overriding variables already set in the environment."""
    if not os.path.exists(_ENV_PATH):
        return
    with open(_ENV_PATH, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, _, val = line.partition('=')
                os.environ.setdefault(key.strip(), _unquote(val))


def _secret_is_published(key):
    return key.strip().lower() in _PUBLISHED_SECRET_KEYS


def _write_generated_secret(key):
    """Persist a generated key. Replace a blank value; never replace a real one."""
    line = f'SECRET_KEY={key}\n'
    if not os.path.exists(_ENV_PATH):
        with open(_ENV_PATH, 'w', encoding='utf-8') as f:
            f.write('# Generated for this machine. This file is gitignored.\n')
            f.write(line)
        return

    with open(_ENV_PATH, encoding='utf-8') as f:
        rows = f.readlines()

    replaced = False
    updated = []
    for row in rows:
        stripped = row.strip()
        if stripped.startswith('SECRET_KEY=') and not stripped.startswith('#'):
            current = _unquote(stripped.split('=', 1)[1])
            if _secret_is_published(current):
                updated.append(line)
                replaced = True
                continue
        updated.append(row if row.endswith('\n') else row + '\n')

    if not replaced:
        if updated and not updated[-1].endswith('\n'):
            updated[-1] += '\n'
        updated.append('\n' + line)

    with open(_ENV_PATH, 'w', encoding='utf-8') as f:
        f.writelines(updated)


def ensure_secret_key():
    """
    Return a unique session key.
    Missing key: generate one and store it in .env.
    Published default: refuse to start, so a copied example cannot sign cookies.
    """
    key = _unquote(os.environ.get('SECRET_KEY', ''))
    if not _secret_is_published(key):
        if len(key) < 16:
            raise SystemExit(
                'Refusing to start: SECRET_KEY must be at least 16 characters. '
                'Set a long random value in .env.'
            )
        return key

    explicit = bool(key)
    if explicit:
        raise SystemExit(
            'Refusing to start: SECRET_KEY is still a published default.\n'
            'Set a long random SECRET_KEY in .env and start again.\n'
            'Example: SECRET_KEY=' + secrets.token_urlsafe(32)
        )

    generated = secrets.token_urlsafe(32)
    os.environ['SECRET_KEY'] = generated
    _write_generated_secret(generated)
    print('[OK] Generated a local SECRET_KEY and saved it in .env (gitignored).')
    return generated


def _get(key, default=''):
    return os.environ.get(key, default)


def _get_int(key, default):
    raw = _get(key, str(default))
    try:
        return int(raw)
    except (TypeError, ValueError):
        print(f'[WARN] {key}={raw!r} is not a number. Using {default}.')
        return default


_load_env_file()

# Email
SMTP_SERVER   = _get('SMTP_SERVER',   'smtp.gmail.com')
SMTP_PORT     = _get_int('SMTP_PORT', 587)
SMTP_EMAIL    = _get('SMTP_EMAIL',    '')
SMTP_PASSWORD = _get('SMTP_PASSWORD', '')
SMTP_FROM     = _get('SMTP_EMAIL',    'homeaffairs@gov.za')
SMTP_FROM_NAME= _get('SMTP_FROM_NAME','SA Home Affairs')

# Twilio SMS
TWILIO_SID    = _get('TWILIO_ACCOUNT_SID', '')
TWILIO_TOKEN  = _get('TWILIO_AUTH_TOKEN',  '')
TWILIO_PHONE  = _get('TWILIO_PHONE_NUMBER','')

# ACLED Conflict Data API
ACLED_KEY     = _get('ACLED_API_KEY', '')
ACLED_EMAIL   = _get('ACLED_EMAIL',   '')

# App
def _write_env_setting(name, value):
    """Write name=value into .env, replacing a blank value and keeping a real one."""
    line = f'{name}={value}\n'
    if not os.path.exists(_ENV_PATH):
        with open(_ENV_PATH, 'w', encoding='utf-8') as f:
            f.write('# Generated for this machine. This file is gitignored.\n')
            f.write(line)
        return
    with open(_ENV_PATH, encoding='utf-8') as f:
        rows = f.readlines()
    replaced = False
    updated = []
    prefix = f'{name}='
    for row in rows:
        stripped = row.strip()
        if stripped.startswith(prefix) and not stripped.startswith('#'):
            current = _unquote(stripped.split('=', 1)[1])
            if not current:
                updated.append(line)
                replaced = True
                continue
        updated.append(row if row.endswith('\n') else row + '\n')
    if not replaced and not any(r.strip().startswith(prefix) and not r.strip().startswith('#') for r in updated):
        if updated and not updated[-1].endswith('\n'):
            updated[-1] += '\n'
        updated.append('\n' + line)
    with open(_ENV_PATH, 'w', encoding='utf-8') as f:
        f.writelines(updated)


def ensure_data_key():
    """Key used to encrypt applicant addresses, phone numbers, and claim text."""
    key = _unquote(os.environ.get('DATA_ENCRYPTION_KEY', ''))
    try:
        raw = base64.urlsafe_b64decode(key.encode()) if key else b''
    except Exception:
        raw = b''
    if len(raw) == 32:
        return key
    if key:
        raise SystemExit(
            'Refusing to start: DATA_ENCRYPTION_KEY is not a valid encryption key. '
            'Remove that line from .env and start again so a new key can be created.'
        )
    generated = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    os.environ['DATA_ENCRYPTION_KEY'] = generated
    _write_env_setting('DATA_ENCRYPTION_KEY', generated)
    print('[OK] Generated a local DATA_ENCRYPTION_KEY and saved it in .env (gitignored).')
    return generated


SECRET_KEY    = ensure_secret_key()
DATA_ENCRYPTION_KEY = ensure_data_key()
FLASK_DEBUG   = _get('FLASK_DEBUG', '') == '1'
SESSION_COOKIE_SECURE = _get('SESSION_COOKIE_SECURE', '') == '1'
PORT          = _get_int('PORT', 5000)

EMAIL_CONFIGURED = bool(SMTP_EMAIL and SMTP_PASSWORD)
SMS_CONFIGURED   = bool(TWILIO_SID and TWILIO_TOKEN and TWILIO_PHONE)
ACLED_CONFIGURED = bool(ACLED_KEY and ACLED_EMAIL)
