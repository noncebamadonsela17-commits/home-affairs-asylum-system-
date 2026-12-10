"""
Authentication & Role-Based Access Control
SA Home Affairs — Asylum Seeker Management System
"""
import os
import sqlite3
from functools import wraps
from urllib.parse import urlparse
from flask import session, redirect, url_for, flash, request
from werkzeug.security import generate_password_hash, check_password_hash
from database import get_db

# One-time passwords for the accounts created on a brand-new database.
# They are written to a gitignored file, never shown on the login page.
# Any account still using one is forced to choose a new password.
PUBLISHED_PASSWORDS = {
    'admin':      'Admin@1234',
    'supervisor': 'Super@1234',
    'senior1':    'Senior@1234',
    'officer1':   'Officer@1234',
}
_CREDENTIALS_FILE = os.path.join(os.path.dirname(__file__), 'data', 'initial_credentials.txt')

# Role hierarchy (higher = more permissions)
ROLE_LEVELS = {
    'Junior Officer':  1,
    'Senior Officer':  2,
    'Supervisor':      3,
    'Admin':           4,
}

ROLE_COLOURS = {
    'Junior Officer': '#17a2b8',
    'Senior Officer': '#006B3F',
    'Supervisor':     '#884ea0',
    'Admin':          '#dc3545',
}


def safe_next_url(value):
    """Allow only same-site paths. Reject absolute and scheme-relative URLs."""
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    if not value or '\\' in value or '\n' in value or '\r' in value:
        return None
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc:
        return None
    if not parsed.path.startswith('/') or parsed.path.startswith('//'):
        return None
    return value


def login_required(f):
    """Decorator — redirects to login if not authenticated."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this page.', 'warning')
            target = safe_next_url(request.full_path) or request.path
            return redirect(url_for('login', next=target))

        user = get_current_user()
        if not user or not user['active']:
            session.clear()
            flash('This account is inactive or no longer exists. Please sign in again.', 'warning')
            return redirect(url_for('login'))

        session['user_role'] = user['role']
        session['user_full_name'] = user['full_name']
        session['username'] = user['username']
        session['must_change_password'] = bool(user['must_change_password'])

        if user['must_change_password'] and request.endpoint not in ('change_password', 'static'):
            return redirect(url_for('change_password'))
        return f(*args, **kwargs)
    return decorated


def role_required(min_role):
    """Decorator — requires a minimum role level."""
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            user_role = session.get('user_role', '')
            if ROLE_LEVELS.get(user_role, 0) < ROLE_LEVELS.get(min_role, 99):
                flash(f'Access denied. {min_role} or higher required.', 'danger')
                return redirect(url_for('dashboard'))
            return f(*args, **kwargs)
        return decorated
    return decorator


def get_current_user():
    """Get the currently logged-in user dict."""
    if 'user_id' not in session:
        return None
    conn = get_db()
    user = conn.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    conn.close()
    return user


def authenticate(username, password):
    """Verify credentials. Returns user row or None."""
    conn = get_db()
    user = conn.execute(
        'SELECT * FROM users WHERE username = ? AND active = 1', (username,)
    ).fetchone()
    conn.close()
    if user and check_password_hash(user['password_hash'], password):
        return user
    return None


def create_user(username, password, full_name, role, email='', phone='', department='', must_change_password=1):
    """Create a new user account. The new officer must replace the password at first login."""
    username = (username or '').strip()
    full_name = (full_name or '').strip()
    role = (role or '').strip()
    if not username or not full_name:
        return False, "Username and full name are required."
    if role not in ROLE_LEVELS:
        return False, "Unknown role."
    if not password or len(password) < 8 or len(password) > 128:
        return False, "Password must be between 8 and 128 characters."

    conn = get_db()
    try:
        conn.execute('''
            INSERT INTO users (username, password_hash, full_name, role, email, phone, department, must_change_password)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (username, generate_password_hash(password), full_name, role, email, phone, department, 1 if must_change_password else 0))
        conn.commit()
        return True, "User created. They must set a new password at first login."
    except sqlite3.IntegrityError:
        return False, "That username already exists."
    except Exception as e:
        return False, str(e)
    finally:
        conn.close()


def update_password(user_id, current_password, new_password):
    """Replace a user's password after checking the current one."""
    if not new_password or len(new_password) < 8 or len(new_password) > 128:
        return False, "Password must be between 8 and 128 characters."
    if new_password == current_password:
        return False, "Choose a password that is different from the current one."

    conn = get_db()
    try:
        user = conn.execute(
            'SELECT * FROM users WHERE id = ? AND active = 1', (user_id,)
        ).fetchone()
        if not user or not check_password_hash(user['password_hash'], current_password):
            return False, "Current password is incorrect."
        conn.execute(
            'UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?',
            (generate_password_hash(new_password), user_id)
        )
        conn.commit()
        return True, "Password updated."
    finally:
        conn.close()


def set_temporary_password(user_id, temporary_password):
    """Replace an officer's password with a temporary one. The old password is not returned."""
    temporary_password = temporary_password or ''
    if len(temporary_password) < 8 or len(temporary_password) > 128:
        return False, "Password must be between 8 and 128 characters."

    conn = get_db()
    try:
        user = conn.execute('SELECT id, password_hash FROM users WHERE id = ?', (user_id,)).fetchone()
        if not user:
            return False, "That officer does not exist."
        if check_password_hash(user['password_hash'], temporary_password):
            return False, "Choose a temporary password that is different from the current one."
        conn.execute(
            'UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?',
            (generate_password_hash(temporary_password), user_id),
        )
        conn.commit()
        return True, "Temporary password saved. They must choose a new one at the next sign-in."
    finally:
        conn.close()


def _write_credential_file(lines):
    """Store temporary passwords outside git. The login page does not show them."""
    os.makedirs(os.path.dirname(_CREDENTIALS_FILE), exist_ok=True)
    with open(_CREDENTIALS_FILE, 'w', encoding='utf-8') as f:
        f.write('Temporary passwords for this machine.\n')
        f.write('Each person must replace theirs at first login, then delete this file.\n\n')
        f.write('username\tpassword\trole\n')
        for line in lines:
            f.write(line + '\n')
    try:
        os.chmod(_CREDENTIALS_FILE, 0o600)
    except OSError:
        pass


def flag_published_passwords():
    """Force a password change on any account that still has a published password."""
    conn = get_db()
    try:
        users = conn.execute('SELECT id, username, password_hash, role FROM users').fetchall()
        still_published = []
        for user in users:
            published = PUBLISHED_PASSWORDS.get(user['username'])
            if published and check_password_hash(user['password_hash'], published):
                conn.execute(
                    'UPDATE users SET must_change_password = 1 WHERE id = ?',
                    (user['id'],)
                )
                still_published.append(f"{user['username']}\t{published}\t{user['role']}")
        conn.commit()
    finally:
        conn.close()

    if still_published:
        _write_credential_file(still_published)
        print(f"[OK] {len(still_published)} account(s) still use a temporary password.")
        print(f"     They are listed in data/initial_credentials.txt and must be changed at next login.")


def seed_default_users():
    """Seed default system users on first run."""
    conn = get_db()
    existing = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    conn.close()
    if existing == 0:
        defaults = [
            ('admin',      PUBLISHED_PASSWORDS['admin'],      'System Administrator',   'Admin',          'admin@homeaffairs.gov.za',   '', 'IT Systems'),
            ('supervisor', PUBLISHED_PASSWORDS['supervisor'], 'Chief Supervisor',       'Supervisor',     'super@homeaffairs.gov.za',   '', 'Asylum Division'),
            ('senior1',    PUBLISHED_PASSWORDS['senior1'],    'Senior Officer Dlamini', 'Senior Officer', 'senior@homeaffairs.gov.za',  '', 'Asylum Processing'),
            ('officer1',   PUBLISHED_PASSWORDS['officer1'],   'Officer Nkosi',          'Junior Officer', 'officer@homeaffairs.gov.za', '', 'Front Desk'),
        ]
        for u in defaults:
            create_user(*u)
        print("[OK] Default users created. Each one must set a new password at first login.")
