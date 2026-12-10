"""
Home Affairs Asylum Seeker Management System
Database Models & Setup
Republic of South Africa - Department of Home Affairs
"""

import hashlib
import hmac
import os
import sqlite3
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken
import config

DB_PATH = os.path.join(os.path.dirname(__file__), 'data', 'asylum_seekers.db')


def get_db():
    """Get a database connection."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Initialize the database with all required tables."""
    conn = get_db()
    cursor = conn.cursor()

    # ------------------------------------------------------------------ #
    # 1. APPLICANTS TABLE
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS applicants (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            case_number         TEXT UNIQUE NOT NULL,
            -- Personal information
            first_name          TEXT NOT NULL,
            last_name           TEXT NOT NULL,
            date_of_birth       TEXT,
            gender              TEXT,
            marital_status      TEXT,
            nationality         TEXT NOT NULL,
            country_of_origin   TEXT NOT NULL,
            ethnicity           TEXT,
            religion            TEXT,
            languages_spoken    TEXT,
            -- Contact & location
            current_address     TEXT,
            phone_number        TEXT,
            email               TEXT,
            -- Entry information
            date_of_arrival     TEXT NOT NULL,
            port_of_entry       TEXT,
            entry_method        TEXT,
            -- Documents
            passport_number     TEXT,
            has_passport        INTEGER DEFAULT 0,
            has_id_document     INTEGER DEFAULT 0,
            documents_submitted TEXT,
            -- Claim details
            reason_for_claim    TEXT NOT NULL,
            persecution_type    TEXT,
            claim_narrative     TEXT,
            previous_asylum_apps TEXT,
            -- Safe country assessment
            traveled_through_safe_countries INTEGER DEFAULT 0,
            safe_countries_traveled TEXT,
            -- Family
            has_dependants      INTEGER DEFAULT 0,
            dependants_count    INTEGER DEFAULT 0,
            dependants_details  TEXT,
            -- Medical
            has_medical_conditions INTEGER DEFAULT 0,
            medical_details     TEXT,
            -- Employment
            employment_status   TEXT,
            skills              TEXT,
            -- System fields
            status              TEXT DEFAULT 'Pending Review',
            risk_level          TEXT DEFAULT 'Unknown',
            eligibility_score   INTEGER DEFAULT 0,
            assigned_officer    TEXT,
            registration_date   TEXT DEFAULT (datetime('now')),
            last_updated        TEXT DEFAULT (datetime('now')),
            notes               TEXT,
            fingerprint_taken   INTEGER DEFAULT 0,
            photo_taken         INTEGER DEFAULT 0,
            interview_date      TEXT,
            interview_completed INTEGER DEFAULT 0,
            decision_date       TEXT,
            decision           TEXT,
            decision_reason     TEXT,
            appeal_filed        INTEGER DEFAULT 0
        )
    ''')

    # ------------------------------------------------------------------ #
    # 2. CASE HISTORY / AUDIT LOG
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS case_history (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            case_number TEXT NOT NULL,
            action      TEXT NOT NULL,
            details     TEXT,
            officer     TEXT,
            timestamp   TEXT DEFAULT (datetime('now'))
        )
    ''')

    # ------------------------------------------------------------------ #
    # 3. OFFICERS TABLE
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS officers (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            username    TEXT UNIQUE NOT NULL,
            full_name   TEXT NOT NULL,
            role        TEXT NOT NULL,
            department  TEXT,
            active      INTEGER DEFAULT 1
        )
    ''')

    # ------------------------------------------------------------------ #
    # 4. ALERTS TABLE
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS alerts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            case_number TEXT,
            alert_type  TEXT NOT NULL,
            message     TEXT NOT NULL,
            severity    TEXT DEFAULT 'Medium',
            resolved    INTEGER DEFAULT 0,
            created_at  TEXT DEFAULT (datetime('now'))
        )
    ''')

    # ------------------------------------------------------------------ #
    # 5. COUNTRY CONFLICT ASSESSMENTS (cached results)
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS country_assessments (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            country_code        TEXT UNIQUE NOT NULL,
            country_name        TEXT NOT NULL,
            conflict_level      TEXT NOT NULL,
            conflict_type       TEXT,
            unhcr_recognized    INTEGER DEFAULT 0,
            travel_advisory     TEXT,
            last_updated        TEXT DEFAULT (datetime('now')),
            source              TEXT,
            notes               TEXT
        )
    ''')

    # ------------------------------------------------------------------ #
    # 6. USERS TABLE (with role-based access)
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name     TEXT NOT NULL,
            role          TEXT NOT NULL DEFAULT 'Junior Officer',
            email         TEXT,
            phone         TEXT,
            department    TEXT,
            active        INTEGER DEFAULT 1,
            last_login    TEXT,
            created_at    TEXT DEFAULT (datetime('now'))
        )
    ''')

    # ------------------------------------------------------------------ #
    # 7. INTERVIEWS TABLE
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS interviews (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            case_number     TEXT NOT NULL,
            interview_date  TEXT NOT NULL,
            interview_time  TEXT NOT NULL,
            officer         TEXT,
            location        TEXT DEFAULT 'Home Affairs Office - Interview Room 1',
            status          TEXT DEFAULT 'Scheduled',
            notes           TEXT,
            outcome         TEXT,
            created_by      TEXT,
            created_at      TEXT DEFAULT (datetime('now')),
            updated_at      TEXT DEFAULT (datetime('now'))
        )
    ''')

    # ------------------------------------------------------------------ #
    # 8. NOTIFICATIONS LOG TABLE
    # ------------------------------------------------------------------ #
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS notifications (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            case_number   TEXT,
            type          TEXT NOT NULL,
            recipient     TEXT,
            subject       TEXT,
            message       TEXT,
            sent          INTEGER DEFAULT 0,
            error_message TEXT,
            created_at    TEXT DEFAULT (datetime('now'))
        )
    ''')

    # Seed default officer (legacy)
    cursor.execute('''
        INSERT OR IGNORE INTO officers (username, full_name, role, department)
        VALUES ('admin', 'System Administrator', 'Senior Officer', 'Home Affairs - Asylum')
    ''')

    _ensure_column(cursor, 'users', 'must_change_password', 'INTEGER NOT NULL DEFAULT 0')
    _ensure_column(cursor, 'applicants', 'passport_fingerprint', 'TEXT')

    conn.commit()
    conn.close()
    print("[OK] Database initialized successfully.")


def _ensure_column(cursor, table, column, definition):
    """Add a column to an existing SQLite table. Names are fixed in code, not user input."""
    existing = {row[1] for row in cursor.execute(f'PRAGMA table_info({table})')}
    if column not in existing:
        cursor.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')


_ENC_PREFIX = 'enc:v1:'
SENSITIVE_FIELDS = (
    'current_address', 'phone_number', 'email', 'claim_narrative',
    'medical_details', 'dependants_details', 'notes', 'decision_reason',
    'passport_number', 'documents_submitted', 'previous_asylum_apps',
)


def _fernet():
    return Fernet(config.DATA_ENCRYPTION_KEY.encode())


def encrypt_field(value):
    """Encrypt a sensitive value. Blank values and existing ciphertext are left unchanged."""
    if value is None:
        return ''
    text = str(value)
    if text == '' or text.startswith(_ENC_PREFIX):
        return text
    token = _fernet().encrypt(text.encode('utf-8')).decode('ascii')
    return _ENC_PREFIX + token


def decrypt_field(value):
    """Return the readable value. Plaintext left from older rows is returned as-is."""
    if value is None:
        return ''
    text = str(value)
    if not text.startswith(_ENC_PREFIX):
        return value
    try:
        return _fernet().decrypt(text[len(_ENC_PREFIX):].encode('ascii')).decode('utf-8')
    except (InvalidToken, ValueError, TypeError):
        return value


def reveal_applicant(row):
    """Copy a database row and decrypt the sensitive columns for display."""
    if row is None:
        return None
    data = dict(row)
    for field in SENSITIVE_FIELDS:
        if field in data and data[field]:
            data[field] = decrypt_field(data[field])
    return data


def passport_fingerprint(passport_number):
    """Lookup token for a passport number. The number itself is stored encrypted."""
    raw = (decrypt_field(passport_number) or '')
    raw = str(raw).strip().upper()
    if not raw:
        return ''
    return hmac.new(
        config.DATA_ENCRYPTION_KEY.encode(), raw.encode('utf-8'), hashlib.sha256
    ).hexdigest()


def migrate_sensitive_fields():
    """Encrypt sensitive columns that are still stored as plaintext."""
    conn = get_db()
    try:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(applicants)')}
        rows = conn.execute('SELECT * FROM applicants').fetchall()
        changed = 0
        for row in rows:
            updates = {}
            for field in SENSITIVE_FIELDS:
                if field not in columns:
                    continue
                current = row[field]
                if current and not str(current).startswith(_ENC_PREFIX):
                    updates[field] = encrypt_field(current)
            if 'passport_fingerprint' in columns:
                source = updates.get('passport_number', row['passport_number'] if 'passport_number' in columns else '')
                fingerprint = passport_fingerprint(decrypt_field(source) if source else '')
                if fingerprint and fingerprint != (row['passport_fingerprint'] or ''):
                    updates['passport_fingerprint'] = fingerprint
            if updates:
                assignments = ', '.join(f'{name} = ?' for name in updates)
                conn.execute(
                    f'UPDATE applicants SET {assignments} WHERE id = ?',
                    list(updates.values()) + [row['id']],
                )
                changed += 1
        conn.commit()
    finally:
        conn.close()
    if changed:
        print(f'[OK] Encrypted sensitive fields on {changed} applicant record(s).')


def next_case_number(conn):
    """
    Next SA-ASY-YYYY-NNNNNN value.
    The caller must hold BEGIN IMMEDIATE until the insert commits,
    so two officers cannot be given the same number.
    """
    year = datetime.now().year
    prefix = f'SA-ASY-{year}-'
    row = conn.execute(
        "SELECT case_number FROM applicants WHERE case_number LIKE ? ORDER BY case_number DESC LIMIT 1",
        (prefix + '%',),
    ).fetchone()
    if not row:
        sequence = 1
    else:
        try:
            sequence = int(str(row['case_number']).rsplit('-', 1)[-1]) + 1
        except ValueError:
            sequence = 1
    return f'{prefix}{sequence:06d}'


def generate_case_number():
    """Return a case number. Prefer next_case_number inside the insert transaction."""
    conn = get_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        number = next_case_number(conn)
        conn.commit()
        return number
    finally:
        conn.close()


def log_case_action(case_number, action, details, officer="System"):
    """Log an action to the case history."""
    conn = get_db()
    conn.execute(
        "INSERT INTO case_history (case_number, action, details, officer) VALUES (?, ?, ?, ?)",
        (case_number, action, details, officer)
    )
    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
