"""
Home Affairs Asylum Seeker Management System v2.0
Main Application — Republic of South Africa
Department of Home Affairs — Refugee and Asylum Seeker Division

New in v2.0:
  - Login system with role-based access
  - Duplicate applicant detection
  - Live conflict data (ACLED + UNHCR APIs)
  - Email & SMS notifications
  - Interview scheduler
"""

from flask import (Flask, render_template, request, redirect,
                   url_for, jsonify, flash, session, g, Response,
                   abort, send_from_directory)
import csv, io, json, os, re, sqlite3
from werkzeug.utils import secure_filename
from datetime import datetime, date, timedelta
from werkzeug.security import generate_password_hash

from database   import (get_db, init_db, next_case_number, log_case_action,
                        encrypt_field, reveal_applicant, passport_fingerprint,
                        migrate_sensitive_fields)
from auth       import (login_required, role_required, authenticate,
                        get_current_user, create_user, seed_default_users,
                        flag_published_passwords, update_password,
                        set_temporary_password,
                        safe_next_url, ROLE_COLOURS, ROLE_LEVELS)
from notifications import (send_status_notification, send_status_sms,
                            send_interview_notification, get_notification_log)
import conflict_api
import config

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = config.SESSION_COOKIE_SECURE

ALLOWED_STATUSES = {
    'Pending Review', 'Pending Interview', 'Requires Investigation',
    'Recommended Approval', 'Likely Rejection - Review Required',
    'Approved', 'Rejected', 'Appealed', 'Deported',
}
ALLOWED_RISKS = {'Low Risk', 'Medium Risk', 'High Risk', 'Very High Risk'}
ALLOWED_DECISIONS = {'Approved', 'Rejected'}
FINAL_STATUSES = {'Approved', 'Rejected', 'Deported'}


def _iso_date(value):
    """Return YYYY-MM-DD, or an empty string when the value is not a real date."""
    value = (value or '').strip()
    if not value:
        return ''
    try:
        datetime.strptime(value, '%Y-%m-%d')
    except ValueError:
        return ''
    return value


def can_record_final_decision():
    """Senior Officer and above may approve, reject, or deport."""
    level = ROLE_LEVELS.get(session.get('user_role', ''), 0)
    return level >= ROLE_LEVELS['Senior Officer']

BASE_DIR       = os.path.dirname(__file__)
COUNTRIES_FILE = os.path.join(BASE_DIR, 'data', 'countries.json')
UPLOAD_DIR     = os.path.join(BASE_DIR, 'uploads')
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_UPLOAD_EXTENSIONS = {'.pdf', '.jpg', '.jpeg', '.png'}
DOCUMENT_TYPES = {
    'passport': 'Passport scan',
    'id': 'ID',
    'photo': 'Photo',
}


def _case_upload_dir(case_number):
    """Folder for one case. Reject anything that is not a real case number."""
    if not re.fullmatch(r'SA-ASY-\d{4}-\d{6}', case_number or ''):
        return None
    return os.path.join(UPLOAD_DIR, case_number)


def list_case_documents(case_number):
    folder = _case_upload_dir(case_number)
    if not folder:
        return []
    index_path = os.path.join(folder, 'index.json')
    if not os.path.isfile(index_path):
        return []
    try:
        with open(index_path, encoding='utf-8') as handle:
            entries = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return []
    return entries if isinstance(entries, list) else []


# ─────────────────────────────────────────────
# CONTEXT PROCESSOR — inject user into all templates
# ─────────────────────────────────────────────
@app.context_processor
def inject_globals():
    role = session.get('user_role', '')
    return {
        'role_colour':     ROLE_COLOURS.get(role, '#6c757d'),
        'email_configured': config.EMAIL_CONFIGURED,
        'sms_configured':   config.SMS_CONFIGURED,
        'acled_configured': config.ACLED_CONFIGURED,
    }


# ─────────────────────────────────────────────
# UTILITIES
# ─────────────────────────────────────────────
def load_countries():
    with open(COUNTRIES_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def country_for_score(country_code, countries_data):
    """Static country record, adjusted when cached or live conflict data disagrees."""
    base = dict(countries_data.get('countries', {}).get(country_code, {}))
    if not country_code:
        return base
    try:
        live = conflict_api.get_live_country_data(country_code)
    except Exception:
        return base
    if not live:
        return base

    acled = live.get('live_acled') or {}
    events = acled.get('total_events')
    fatalities = int(acled.get('total_fatalities') or 0)
    modifier = base.get('score_modifier', 0)
    notes = []
    if events is not None and (events >= 50 or fatalities >= 25):
        base['conflict_active'] = True
        if modifier < 15:
            base['score_modifier'] = min(40, modifier + 20)
            notes.append(
                f"ACLED recorded {events} conflict events and {fatalities} fatalities in the last 90 days."
            )
    if live.get('unhcr_designated') and not base.get('unhcr_designated'):
        base['unhcr_designated'] = True
        if base.get('score_modifier', 0) < 10:
            base['score_modifier'] = base.get('score_modifier', 0) + 10
            notes.append('UNHCR lists this country as a major source of refugees.')
    if notes:
        base['live_score_note'] = ' '.join(notes)
    return base


def calculate_eligibility_score(data, countries_data, country=None):
    score = 50
    country_code = data.get('country_code', '')
    if country is None:
        country = country_for_score(country_code, countries_data)
    score += country.get('score_modifier', 0)

    p_types      = countries_data.get('persecution_types', {})
    persecution  = data.get('persecution_type', '')
    p_type       = p_types.get(persecution, {})
    if p_type.get('valid', False):
        score += 10
    else:
        score -= 20

    if data.get('has_passport') == '1':  score += 5
    if data.get('has_id_document') == '1': score += 3
    if data.get('traveled_through_safe_countries') == '1':
        if data.get('safe_countries_traveled', ''): score -= 15
    if data.get('has_dependants') == '1': score += 3

    narrative = data.get('claim_narrative', '')
    if len(narrative) > 300:  score += 5
    elif len(narrative) < 50: score -= 10

    if data.get('previous_asylum_apps', '') and len(data.get('previous_asylum_apps','')) > 10:
        score -= 10

    return max(0, min(100, score))


def determine_risk_level(score, country_code=''):
    if score >= 70: return 'Low Risk'
    if score >= 50: return 'Medium Risk'
    if score >= 30: return 'High Risk'
    return 'Very High Risk'


def determine_status(score):
    if score >= 70: return 'Recommended Approval'
    if score >= 50: return 'Pending Interview'
    if score >= 30: return 'Requires Investigation'
    return 'Likely Rejection - Review Required'


def find_duplicates(first_name, last_name, date_of_birth='', passport_number='', exclude_case=None, conn=None):
    """
    Match a specific person: same name and date of birth, or the same passport.
    A shared birthday and nationality is not treated as a duplicate.
    """
    own_connection = conn is None
    if own_connection:
        conn = get_db()

    clauses, params = [], []
    first = (first_name or '').strip().lower()
    last = (last_name or '').strip().lower()
    born = (date_of_birth or '').strip()
    if first and last and born:
        clauses.append("(LOWER(first_name) = ? AND LOWER(last_name) = ? AND date_of_birth = ?)")
        params.extend([first, last, born])

    fingerprint = passport_fingerprint(passport_number)
    if fingerprint:
        clauses.append("passport_fingerprint = ?")
        params.append(fingerprint)

    if not clauses:
        if own_connection:
            conn.close()
        return []

    query = f"SELECT * FROM applicants WHERE ({' OR '.join(clauses)})"
    if exclude_case:
        query += " AND case_number != ?"
        params.append(exclude_case)
    rows = conn.execute(query, params).fetchall()
    if own_connection:
        conn.close()
    return rows


# ─────────────────────────────────────────────
# AUTH ROUTES
# ─────────────────────────────────────────────
@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        if session.get('must_change_password'):
            return redirect(url_for('change_password'))
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user     = authenticate(username, password)

        if user:
            session.clear()
            session['user_id']        = user['id']
            session['user_role']      = user['role']
            session['user_full_name'] = user['full_name']
            session['username']       = user['username']
            session['must_change_password'] = bool(user['must_change_password'])
            # Update last login
            conn = get_db()
            conn.execute("UPDATE users SET last_login = ? WHERE id = ?",
                         (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), user['id']))
            conn.commit()
            conn.close()
            flash(f'Welcome back, {user["full_name"]}!', 'success')
            if user['must_change_password']:
                return redirect(url_for('change_password'))
            next_url = safe_next_url(request.form.get('next')) or url_for('dashboard')
            return redirect(next_url)
        else:
            flash('Invalid username or password. Please try again.', 'danger')

    return render_template('login.html', next_url=safe_next_url(request.args.get('next', '')) or '')


@app.route('/logout')
def logout():
    name = session.get('user_full_name', 'User')
    session.clear()
    flash(f'You have been signed out, {name}.', 'success')
    return redirect(url_for('login'))


@app.route('/account/password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        current = request.form.get('current_password', '')
        new = request.form.get('new_password', '')
        confirm = request.form.get('confirm_password', '')
        if new != confirm:
            flash('New password and confirmation do not match.', 'danger')
        else:
            ok, msg = update_password(session['user_id'], current, new)
            flash(msg, 'success' if ok else 'danger')
            if ok:
                session['must_change_password'] = False
                return redirect(url_for('dashboard'))
    return render_template('change_password.html')


# ─────────────────────────────────────────────
# MAIN ROUTES
# ─────────────────────────────────────────────
@app.route('/')
@login_required
def index():
    return redirect(url_for('dashboard'))


@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db()
    total       = conn.execute("SELECT COUNT(*) FROM applicants").fetchone()[0]
    pending     = conn.execute("SELECT COUNT(*) FROM applicants WHERE status LIKE '%Pending%'").fetchone()[0]
    approved    = conn.execute("SELECT COUNT(*) FROM applicants WHERE status = 'Approved'").fetchone()[0]
    rejected    = conn.execute("SELECT COUNT(*) FROM applicants WHERE status = 'Rejected'").fetchone()[0]
    interview   = conn.execute("SELECT COUNT(*) FROM applicants WHERE status LIKE '%Interview%'").fetchone()[0]
    investigation = conn.execute("SELECT COUNT(*) FROM applicants WHERE status LIKE '%Investigation%'").fetchone()[0]
    high_risk   = conn.execute("SELECT COUNT(*) FROM applicants WHERE risk_level IN ('High Risk','Very High Risk')").fetchone()[0]

    top_countries = conn.execute("""
        SELECT country_of_origin, COUNT(*) as count FROM applicants
        GROUP BY country_of_origin ORDER BY count DESC LIMIT 10
    """).fetchall()

    monthly_data = conn.execute("""
        SELECT strftime('%Y-%m', registration_date) as month, COUNT(*) as count
        FROM applicants WHERE registration_date >= date('now','-6 months')
        GROUP BY month ORDER BY month
    """).fetchall()

    status_dist = conn.execute("""
        SELECT status, COUNT(*) as count FROM applicants
        GROUP BY status ORDER BY count DESC
    """).fetchall()

    risk_dist = conn.execute("""
        SELECT risk_level, COUNT(*) as count FROM applicants GROUP BY risk_level
    """).fetchall()

    recent = conn.execute("""
        SELECT case_number, first_name, last_name, country_of_origin,
               nationality, status, risk_level, registration_date, eligibility_score
        FROM applicants ORDER BY registration_date DESC LIMIT 10
    """).fetchall()

    alerts = conn.execute("""
        SELECT * FROM alerts WHERE resolved = 0 ORDER BY created_at DESC LIMIT 5
    """).fetchall()

    today_interviews = conn.execute("""
        SELECT i.*, a.first_name, a.last_name, a.country_of_origin
        FROM interviews i LEFT JOIN applicants a ON i.case_number = a.case_number
        WHERE i.interview_date = ? AND i.status = 'Scheduled'
        ORDER BY i.interview_time
    """, (date.today().isoformat(),)).fetchall()

    conn.close()

    stats = dict(total=total, pending=pending, approved=approved, rejected=rejected,
                 interview=interview, investigation=investigation, high_risk=high_risk)

    conflict_summary = conflict_api.get_conflict_summary()

    return render_template('dashboard.html',
        stats=stats, top_countries=top_countries, monthly_data=monthly_data,
        status_dist=status_dist, risk_dist=risk_dist, recent=recent,
        alerts=alerts, today_interviews=today_interviews,
        conflict_summary=conflict_summary)


# Fields the registration form marks as required. A blank value must not create a case.
REQUIRED_REGISTRATION_FIELDS = (
    ('first_name', 'First Name(s)'),
    ('last_name', 'Last Name / Surname'),
    ('gender', 'Gender'),
    ('nationality', 'Nationality'),
    ('country_code', 'Country of Origin'),
    ('date_of_arrival', 'Date of Arrival in South Africa'),
    ('persecution_type', 'Primary Reason for Asylum Claim'),
    ('reason_for_claim', 'Brief Reason'),
    ('claim_narrative', 'Detailed Claim Narrative'),
)


def _parse_registration_date(value):
    """Return a real calendar date, or None when the text is not a possible date."""
    try:
        return date.fromisoformat((value or '').strip())
    except ValueError:
        return None


def _oldest_possible_date(today):
    """A living applicant cannot have a date more than 120 years ago."""
    try:
        return today.replace(year=today.year - 120)
    except ValueError:
        return today.replace(year=today.year - 120, day=28)


def registration_field_errors(data):
    """Name each required field that is missing and each date that cannot exist."""
    errors = {}
    for key, label in REQUIRED_REGISTRATION_FIELDS:
        if not (data.get(key) or '').strip():
            errors[key] = f'{label} is required.'

    today = date.today()
    oldest = _oldest_possible_date(today)
    dob_raw = (data.get('date_of_birth') or '').strip()
    arrival_raw = (data.get('date_of_arrival') or '').strip()
    dob = _parse_registration_date(dob_raw) if dob_raw else None
    arrival = _parse_registration_date(arrival_raw) if arrival_raw else None

    if dob_raw:
        if dob is None or dob < oldest:
            errors['date_of_birth'] = 'Date of Birth is not a possible date.'
        elif dob > today:
            errors['date_of_birth'] = 'Date of Birth cannot be in the future.'

    if arrival_raw and 'date_of_arrival' not in errors:
        if arrival is None or arrival < oldest:
            errors['date_of_arrival'] = 'Date of Arrival in South Africa is not a possible date.'
        elif arrival > today:
            errors['date_of_arrival'] = 'Date of Arrival in South Africa cannot be in the future.'
        elif dob and 'date_of_birth' not in errors and arrival < dob:
            errors['date_of_arrival'] = 'Date of Arrival in South Africa cannot be before Date of Birth.'

    return errors


# ─────────────────────────────────────────────
# REGISTRATION
# ─────────────────────────────────────────────
@app.route('/register', methods=['GET', 'POST'])
@login_required
def register():
    countries = load_countries()

    if request.method == 'POST':
        data = request.form.to_dict()
        field_errors = registration_field_errors(data)
        if field_errors:
            return render_template(
                'register.html', countries=countries, data=data,
                duplicates=[], field_errors=field_errors,
            )

        country_code = data.get('country_code', '')
        country_info = country_for_score(country_code, countries)
        score        = calculate_eligibility_score(data, countries, country_info)
        risk_level   = determine_risk_level(score, country_code)
        status       = determine_status(score)
        country_name = country_info.get('name', data.get('country_of_origin', ''))
        officer = session.get('user_full_name', 'Officer')

        conn = get_db()
        try:
            conn.execute('BEGIN IMMEDIATE')
            duplicates = find_duplicates(
                data.get('first_name', ''), data.get('last_name', ''),
                data.get('date_of_birth', ''), data.get('passport_number', ''),
                conn=conn,
            )
            if duplicates and data.get('confirm_duplicate') != '1':
                conn.rollback()
                conn.close()
                flash('An existing case matches this name and date of birth, or this passport number. Open that case, or tick the box to register a separate application.', 'warning')
                return render_template('register.html', countries=countries, data=data, duplicates=duplicates)

            case_number = next_case_number(conn)
            conn.execute("""
                INSERT INTO applicants (
                    case_number, first_name, last_name, date_of_birth, gender,
                    marital_status, nationality, country_of_origin, ethnicity,
                    religion, languages_spoken, current_address, phone_number, email,
                    date_of_arrival, port_of_entry, entry_method,
                    passport_number, passport_fingerprint, has_passport, has_id_document, documents_submitted,
                    reason_for_claim, persecution_type, claim_narrative,
                    previous_asylum_apps, traveled_through_safe_countries,
                    safe_countries_traveled, has_dependants, dependants_count,
                    dependants_details, has_medical_conditions, medical_details,
                    employment_status, skills,
                    status, risk_level, eligibility_score, fingerprint_taken, photo_taken
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                case_number,
                data.get('first_name',''), data.get('last_name',''), data.get('date_of_birth',''),
                data.get('gender',''), data.get('marital_status',''), data.get('nationality',''),
                country_name, data.get('ethnicity',''), data.get('religion',''),
                data.get('languages_spoken',''),
                encrypt_field(data.get('current_address','')),
                encrypt_field(data.get('phone_number','')),
                encrypt_field(data.get('email','')),
                data.get('date_of_arrival',''), data.get('port_of_entry',''), data.get('entry_method',''),
                encrypt_field(data.get('passport_number','')),
                passport_fingerprint(data.get('passport_number','')),
                1 if data.get('has_passport')=='1' else 0,
                1 if data.get('has_id_document')=='1' else 0,
                encrypt_field(data.get('documents_submitted','')),
                data.get('reason_for_claim',''),
                data.get('persecution_type',''),
                encrypt_field(data.get('claim_narrative','')),
                encrypt_field(data.get('previous_asylum_apps','')),
                1 if data.get('traveled_through_safe_countries')=='1' else 0,
                data.get('safe_countries_traveled',''),
                1 if data.get('has_dependants')=='1' else 0,
                int(data.get('dependants_count',0) or 0),
                encrypt_field(data.get('dependants_details','')),
                1 if data.get('has_medical_conditions')=='1' else 0,
                encrypt_field(data.get('medical_details','')),
                data.get('employment_status',''), data.get('skills',''),
                status, risk_level, score,
                1 if data.get('fingerprint_taken')=='1' else 0,
                1 if data.get('photo_taken')=='1' else 0,
            ))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            conn.close()
            flash('Could not allocate a unique case number. Please submit the form again.', 'danger')
            return render_template('register.html', countries=countries, data=data, duplicates=[])
        except Exception as e:
            conn.rollback()
            conn.close()
            flash(f'Error registering applicant: {str(e)}', 'danger')
            return render_template('register.html', countries=countries, data=data, duplicates=[])

        detail = f"Registered by {officer}. Score: {score}/100. Status: {status}"
        if country_info.get('live_score_note'):
            detail += ' Live data: ' + country_info['live_score_note']
        log_case_action(case_number, "Registration", detail, officer)

        if score < 30 or risk_level in ['High Risk', 'Very High Risk']:
            conn.execute("""
                INSERT INTO alerts (case_number, alert_type, message, severity)
                VALUES (?, 'Risk Alert', ?, 'High')
            """, (case_number, f"High-risk applicant. Score: {score}/100. Country: {country_name}."))
            conn.commit()

        if country_info.get('score_modifier', 0) < 0:
            conn.execute("""
                INSERT INTO alerts (case_number, alert_type, message, severity)
                VALUES (?, 'Fraud Risk', ?, 'High')
            """, (case_number, f"Applicant from {country_name} — LOW conflict country. Thorough verification required."))
            conn.commit()

        conn.close()
        flash(f'Applicant registered! Case Number: {case_number}', 'success')
        return redirect(url_for('case_detail', case_number=case_number))

    return render_template('register.html', countries=countries, data={}, duplicates=[])


# ─────────────────────────────────────────────
# DUPLICATE DETECTION API
# ─────────────────────────────────────────────
@app.route('/api/check-duplicate', methods=['POST'])
@login_required
def api_check_duplicate():
    data = request.get_json(silent=True) or {}
    first_name   = data.get('first_name', '')
    last_name    = data.get('last_name', '')
    date_of_birth= data.get('date_of_birth', '')
    passport_number = data.get('passport_number', '')

    if not (first_name and last_name and date_of_birth) and not passport_number:
        return jsonify({'duplicates': [], 'count': 0})

    duplicates = find_duplicates(first_name, last_name, date_of_birth, passport_number)
    result = []
    for d in duplicates:
        result.append({
            'case_number':      d['case_number'],
            'full_name':        f"{d['first_name']} {d['last_name']}",
            'nationality':      d['nationality'],
            'country_of_origin':d['country_of_origin'],
            'date_of_birth':    d['date_of_birth'] or '',
            'status':           d['status'],
            'risk_level':       d['risk_level'],
            'registration_date':d['registration_date'][:10] if d['registration_date'] else '',
            'eligibility_score':d['eligibility_score'],
        })

    return jsonify({'duplicates': result, 'count': len(result)})


# ─────────────────────────────────────────────
# CASES
# ─────────────────────────────────────────────
@app.route('/cases')
@login_required
def cases():
    conn   = get_db()
    sf     = request.args.get('status', '')
    rf     = request.args.get('risk', '')
    cf     = request.args.get('country', '')
    search = request.args.get('search', '')
    date_from = _iso_date(request.args.get('date_from', ''))
    date_to = _iso_date(request.args.get('date_to', ''))
    apply_from, apply_to = date_from, date_to
    if apply_from and apply_to and apply_from > apply_to:
        flash('The From date is after the To date, so the dates were not applied.', 'warning')
        apply_from = ''
        apply_to = ''

    query, params = "SELECT * FROM applicants WHERE 1=1", []
    if sf:     query += " AND status = ?";              params.append(sf)
    if rf:     query += " AND risk_level = ?";          params.append(rf)
    if cf:     query += " AND country_of_origin = ?";   params.append(cf)
    if apply_from:
        query += " AND date(registration_date) >= date(?)"
        params.append(apply_from)
    if apply_to:
        query += " AND date(registration_date) <= date(?)"
        params.append(apply_to)
    if search:
        query += " AND (case_number LIKE ? OR first_name LIKE ? OR last_name LIKE ? OR nationality LIKE ?)"
        params.extend([f'%{search}%']*4)
    query += " ORDER BY registration_date DESC"

    applicants    = conn.execute(query, params).fetchall()
    statuses      = conn.execute("SELECT DISTINCT status FROM applicants ORDER BY status").fetchall()
    risk_levels   = conn.execute("SELECT DISTINCT risk_level FROM applicants ORDER BY risk_level").fetchall()
    all_countries = conn.execute("SELECT DISTINCT country_of_origin FROM applicants ORDER BY country_of_origin").fetchall()
    conn.close()

    return render_template('cases.html', applicants=applicants,
                           statuses=statuses, risk_levels=risk_levels,
                           all_countries=all_countries,
                           filters=dict(status=sf, risk=rf, country=cf, search=search,
                                        date_from=date_from, date_to=date_to))


@app.route('/case/<case_number>')
@login_required
def case_detail(case_number):
    conn      = get_db()
    applicant = conn.execute("SELECT * FROM applicants WHERE case_number = ?", (case_number,)).fetchone()
    if not applicant:
        conn.close()
        flash('Case not found.', 'danger')
        return redirect(url_for('cases'))
    applicant = reveal_applicant(applicant)
    officer = session.get('user_full_name', 'Officer')
    log_case_action(case_number, 'Case viewed', 'Case file opened', officer)

    history   = conn.execute("SELECT * FROM case_history WHERE case_number = ? ORDER BY timestamp DESC", (case_number,)).fetchall()
    alerts    = conn.execute("SELECT * FROM alerts WHERE case_number = ? ORDER BY created_at DESC", (case_number,)).fetchall()
    interviews= conn.execute("SELECT * FROM interviews WHERE case_number = ? ORDER BY interview_date DESC", (case_number,)).fetchall()
    notif_log = get_notification_log(case_number, limit=10)
    conn.close()

    countries    = load_countries()
    country_info = None
    for code, info in countries['countries'].items():
        if info['name'] == applicant['country_of_origin']:
            country_info = dict(info); country_info['code'] = code
            break

    documents = list_case_documents(case_number)
    return render_template('case_detail.html', applicant=applicant, history=history,
                           alerts=alerts, country_info=country_info, countries=countries,
                           interviews=interviews, notif_log=notif_log, documents=documents)


@app.route('/case/<case_number>/documents', methods=['POST'])
@login_required
def upload_case_document(case_number):
    folder = _case_upload_dir(case_number)
    if folder is None:
        flash('Case not found.', 'danger')
        return redirect(url_for('cases'))

    conn = get_db()
    exists = conn.execute(
        "SELECT 1 FROM applicants WHERE case_number = ?", (case_number,)
    ).fetchone()
    conn.close()
    if not exists:
        flash('Case not found.', 'danger')
        return redirect(url_for('cases'))

    kind = request.form.get('document_type', '')
    if kind not in DOCUMENT_TYPES:
        flash('Choose a passport scan, an ID, or a photo.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))

    upload = request.files.get('document')
    original = secure_filename(upload.filename) if upload and upload.filename else ''
    ext = os.path.splitext(original)[1].lower()
    if not original or ext not in ALLOWED_UPLOAD_EXTENSIONS:
        flash('That file type is not allowed. Use a PDF, JPG, or PNG.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))

    data = upload.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        flash('That file is empty.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))
    if len(data) > MAX_UPLOAD_BYTES:
        flash('That file is too large. The limit is 5 MB.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))

    os.makedirs(folder, exist_ok=True)
    stored = f"{kind}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{original}"
    with open(os.path.join(folder, stored), 'wb') as handle:
        handle.write(data)

    entries = list_case_documents(case_number)
    entries.append({
        'label': DOCUMENT_TYPES[kind],
        'filename': original,
        'stored': stored,
        'uploaded_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
    })
    with open(os.path.join(folder, 'index.json'), 'w', encoding='utf-8') as handle:
        json.dump(entries, handle)

    officer = session.get('user_full_name', 'Officer')
    log_case_action(
        case_number, 'Document uploaded',
        f"{DOCUMENT_TYPES[kind]}: {original}", officer,
    )
    flash(f'{DOCUMENT_TYPES[kind]} saved.', 'success')
    return redirect(url_for('case_detail', case_number=case_number))


@app.route('/case/<case_number>/documents/<stored>')
@login_required
def download_case_document(case_number, stored):
    folder = _case_upload_dir(case_number)
    if folder is None or not re.fullmatch(r'[A-Za-z0-9._-]+', stored or ''):
        abort(404)
    known = {item.get('stored') for item in list_case_documents(case_number)}
    if stored not in known or not os.path.isfile(os.path.join(folder, stored)):
        abort(404)
    return send_from_directory(folder, stored, as_attachment=True)


@app.route('/case/<case_number>/update', methods=['POST'])
@login_required
def update_case(case_number):
    conn    = get_db()
    applicant = conn.execute(
        "SELECT * FROM applicants WHERE case_number = ?", (case_number,)
    ).fetchone()
    if not applicant:
        conn.close()
        flash('Case not found.', 'danger')
        return redirect(url_for('cases'))

    data    = request.form.to_dict()
    action  = data.get('action', 'Update')
    officer = session.get('user_full_name', 'Officer')

    requested_status = data.get('status', '')
    requested_decision = data.get('decision', '')
    requested_risk = data.get('risk_level', '')

    if requested_status and requested_status not in ALLOWED_STATUSES:
        conn.close()
        flash('That status is not recognised.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))
    if requested_decision and requested_decision not in ALLOWED_DECISIONS:
        conn.close()
        flash('That decision is not recognised.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))
    if requested_risk and requested_risk not in ALLOWED_RISKS:
        conn.close()
        flash('That risk level is not recognised.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))
    if requested_status == 'Appealed':
        conn.close()
        flash('Record an appeal with a reason. A Senior Officer or above does this on a decided case.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))

    if not can_record_final_decision():
        changing_decision = bool(requested_decision)
        changing_final_status = (
            requested_status
            and requested_status != applicant['status']
            and (requested_status in FINAL_STATUSES or applicant['status'] in FINAL_STATUSES)
        )
        if changing_decision or changing_final_status:
            conn.close()
            flash('Access denied. Senior Officer or higher is required to approve, reject, or deport.', 'danger')
            return redirect(url_for('case_detail', case_number=case_number))
        data.pop('decision', None)
        data.pop('decision_reason', None)

    updates = {}
    for field in ['status','risk_level','assigned_officer','notes','interview_date','decision','decision_reason']:
        if field in data and data[field]:
            updates[field] = data[field]

    if 'decision' in updates:
        updates['decision_date'] = datetime.now().strftime('%Y-%m-%d')
        updates['status']        = updates['decision']

    for private_field in ('notes', 'decision_reason'):
        if private_field in updates:
            updates[private_field] = encrypt_field(updates[private_field])

    if updates:
        updates['last_updated'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        set_clause = ', '.join([f"{k} = ?" for k in updates])
        conn.execute(f"UPDATE applicants SET {set_clause} WHERE case_number = ?",
                     list(updates.values()) + [case_number])
        conn.commit()

    log_case_action(case_number, action,
                    ", ".join(f"{k}={v}" for k,v in updates.items() if k != 'last_updated'), officer)

    # Auto-send notification if status changed to key status
    new_status = updates.get('status', '')
    if new_status in ['Approved', 'Rejected', 'Pending Interview']:
        applicant = reveal_applicant(conn.execute("SELECT * FROM applicants WHERE case_number = ?", (case_number,)).fetchone())
        if applicant:
            name = f"{applicant['first_name']} {applicant['last_name']}"
            if applicant['email']:
                ok, msg = send_status_notification(case_number, name, applicant['email'], new_status)
                flash(f"Email {'sent' if ok else 'failed'}: {msg}", 'success' if ok else 'warning')
            if applicant['phone_number']:
                send_status_sms(case_number, applicant['phone_number'], new_status)

    conn.close()
    flash(f'Case {case_number} updated.', 'success')
    return redirect(url_for('case_detail', case_number=case_number))


@app.route('/case/<case_number>/appeal', methods=['POST'])
@login_required
def file_appeal(case_number):
    """A Senior Officer or above records an appeal on a decided case."""
    if not can_record_final_decision():
        flash('Access denied. A Senior Officer or above records an appeal.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))

    reason = (request.form.get('appeal_reason') or '').strip()
    if not reason:
        flash('An appeal needs a reason.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))

    conn = get_db()
    applicant = conn.execute(
        "SELECT * FROM applicants WHERE case_number = ?", (case_number,)
    ).fetchone()
    if not applicant:
        conn.close()
        flash('Case not found.', 'danger')
        return redirect(url_for('cases'))
    if applicant['status'] not in FINAL_STATUSES:
        conn.close()
        flash('An appeal can only be recorded on a decided case.', 'danger')
        return redirect(url_for('case_detail', case_number=case_number))

    officer = session.get('user_full_name', 'Officer')
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    conn.execute(
        "UPDATE applicants SET appeal_filed = 1, status = ?, last_updated = ? WHERE case_number = ?",
        ('Appealed', now, case_number),
    )
    conn.commit()
    conn.close()
    log_case_action(case_number, 'Appeal filed', reason, officer)
    flash(f'Appeal recorded on {case_number}.', 'success')
    return redirect(url_for('case_detail', case_number=case_number))


# ─────────────────────────────────────────────
# INTERVIEWS
# ─────────────────────────────────────────────
@app.route('/interviews')
@login_required
def interviews():
    conn = get_db()
    today = date.today().isoformat()

    all_iv = conn.execute("""
        SELECT i.*, a.first_name, a.last_name, a.nationality, a.country_of_origin
        FROM interviews i LEFT JOIN applicants a ON i.case_number = a.case_number
        ORDER BY i.interview_date DESC, i.interview_time
    """).fetchall()

    today_iv = conn.execute("""
        SELECT i.*, a.first_name, a.last_name, a.country_of_origin
        FROM interviews i LEFT JOIN applicants a ON i.case_number = a.case_number
        WHERE i.interview_date = ? ORDER BY i.interview_time
    """, (today,)).fetchall()

    pending_cases = conn.execute("""
        SELECT case_number, first_name, last_name FROM applicants
        WHERE status NOT IN ('Approved','Rejected','Deported')
        ORDER BY first_name
    """).fetchall()

    stats = {
        'total':     conn.execute("SELECT COUNT(*) FROM interviews").fetchone()[0],
        'scheduled': conn.execute("SELECT COUNT(*) FROM interviews WHERE status = 'Scheduled'").fetchone()[0],
        'completed': conn.execute("SELECT COUNT(*) FROM interviews WHERE status = 'Completed'").fetchone()[0],
        'no_show':   conn.execute("SELECT COUNT(*) FROM interviews WHERE status = 'No Show'").fetchone()[0],
        'today':     conn.execute("SELECT COUNT(*) FROM interviews WHERE interview_date = ?", (today,)).fetchone()[0],
    }
    conn.close()

    return render_template('interviews.html',
                           interviews=all_iv, today_interviews=today_iv,
                           pending_cases=pending_cases, stats=stats,
                           today_date=today,
                           min_date=today)


@app.route('/interviews/book', methods=['POST'])
@login_required
def book_interview():
    data        = request.form.to_dict()
    case_number = data.get('case_number', '').strip()
    iv_date     = data.get('interview_date', '')
    iv_time     = data.get('interview_time', '')
    officer     = data.get('officer', session.get('user_full_name', ''))
    location    = data.get('location', 'Home Affairs Office - Interview Room 1')
    notes       = data.get('notes', '')
    send_notif  = data.get('send_notification', '0') == '1'

    if not (case_number and iv_date and iv_time):
        flash('Please fill in all required fields.', 'danger')
        return redirect(url_for('interviews'))

    conn = get_db()
    applicant = conn.execute("SELECT * FROM applicants WHERE case_number = ?", (case_number,)).fetchone()
    if not applicant:
        conn.close()
        flash(f'Case {case_number} not found.', 'danger')
        return redirect(url_for('interviews'))

    applicant = reveal_applicant(applicant)

    conn.execute("""
        INSERT INTO interviews (case_number, interview_date, interview_time, officer, location, notes, created_by)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (case_number, iv_date, iv_time, officer, location, notes, session.get('user_full_name', '')))

    kept_decision = applicant['status'] in FINAL_STATUSES
    if not kept_decision:
        conn.execute("UPDATE applicants SET status = 'Pending Interview', last_updated = ? WHERE case_number = ?",
                     (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), case_number))
    conn.commit()

    log_case_action(case_number, "Interview Scheduled",
                    f"Interview on {iv_date} at {iv_time} in {location}",
                    session.get('user_full_name', 'Officer'))

    if send_notif and applicant['email']:
        ok, msg = send_interview_notification(
            case_number,
            f"{applicant['first_name']} {applicant['last_name']}",
            applicant['email'], iv_date, iv_time, location
        )
        flash(f"Notification {'sent' if ok else 'failed'}: {msg}", 'success' if ok else 'warning')

    conn.close()
    if kept_decision:
        flash(f'Interview scheduled for {iv_date} at {iv_time}. The recorded decision stays {applicant["status"]}.', 'success')
    else:
        flash(f'Interview scheduled for {iv_date} at {iv_time}.', 'success')
    return redirect(url_for('interviews'))


@app.route('/interviews/<int:interview_id>')
@login_required
def interview_detail(interview_id):
    conn = get_db()
    interview = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
    if not interview:
        conn.close()
        flash('Interview not found.', 'danger')
        return redirect(url_for('interviews'))

    applicant = reveal_applicant(conn.execute("SELECT * FROM applicants WHERE case_number = ?",
                             (interview['case_number'],)).fetchone())
    conn.close()
    return render_template('interview_detail.html', interview=interview, applicant=applicant)


@app.route('/interviews/<int:interview_id>/update', methods=['POST'])
@login_required
def update_interview(interview_id):
    data    = request.form.to_dict()
    conn    = get_db()
    iv      = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
    if not iv:
        conn.close()
        flash('Interview not found.', 'danger')
        return redirect(url_for('interviews'))

    allowed_interview_status = {'Scheduled', 'Completed', 'No Show', 'Rescheduled', 'Cancelled'}
    new_status = data.get('status') or iv['status']
    if new_status not in allowed_interview_status:
        conn.close()
        flash('That interview status is not recognised.', 'danger')
        return redirect(url_for('interview_detail', interview_id=interview_id))
    outcome    = data.get('outcome', '')
    new_date   = data.get('new_date') or iv['interview_date']
    new_time   = data.get('new_time') or iv['interview_time']

    conn.execute("""
        UPDATE interviews SET status = ?, outcome = ?, interview_date = ?,
        interview_time = ?, updated_at = ? WHERE id = ?
    """, (new_status, outcome, new_date, new_time,
          datetime.now().strftime('%Y-%m-%d %H:%M:%S'), interview_id))

    # If no-show, flag on case
    if new_status == 'No Show':
        conn.execute("""
            INSERT INTO alerts (case_number, alert_type, message, severity)
            VALUES (?, 'No Show', ?, 'High')
        """, (iv['case_number'], f"Applicant did not attend interview scheduled for {iv['interview_date']} {iv['interview_time']}."))

    conn.commit()
    log_case_action(iv['case_number'], f"Interview {new_status}",
                    f"Interview #{interview_id} updated to {new_status}. {outcome[:80] if outcome else ''}",
                    session.get('user_full_name', 'Officer'))
    conn.close()

    flash('Interview updated.', 'success')
    return redirect(url_for('interview_detail', interview_id=interview_id))


# ─────────────────────────────────────────────
# NOTIFICATIONS
# ─────────────────────────────────────────────
@app.route('/notify/send', methods=['POST'])
@login_required
def send_notification_manual():
    data       = request.form.to_dict()
    case_number= data.get('case_number', '')
    notif_type = data.get('notification_type', 'status')

    conn = get_db()
    applicant = reveal_applicant(conn.execute("SELECT * FROM applicants WHERE case_number = ?", (case_number,)).fetchone())
    conn.close()

    if not applicant:
        flash('Applicant not found.', 'danger')
        return redirect(request.referrer or url_for('cases'))

    name = f"{applicant['first_name']} {applicant['last_name']}"

    if notif_type == 'interview_reminder':
        iv_id = data.get('interview_id')
        if iv_id:
            conn = get_db()
            iv = conn.execute("SELECT * FROM interviews WHERE id = ?", (iv_id,)).fetchone()
            conn.close()
            if iv:
                ok, msg = send_interview_notification(
                    case_number, name, applicant['email'],
                    iv['interview_date'], iv['interview_time'], iv['location']
                )
                flash(f"Notification {'sent' if ok else 'failed'}: {msg}", 'success' if ok else 'warning')
                return redirect(url_for('interview_detail', interview_id=iv_id))
    else:
        ok, msg = send_status_notification(case_number, name, applicant['email'], applicant['status'])
        flash(f"Notification {'sent' if ok else 'failed'}: {msg}", 'success' if ok else 'warning')

    return redirect(request.referrer or url_for('case_detail', case_number=case_number))


# ─────────────────────────────────────────────
# ASSESSMENT
# ─────────────────────────────────────────────
@app.route('/assessment')
@login_required
def assessment():
    return render_template('assessment.html', countries=load_countries())


@app.route('/api/assess', methods=['POST'])
@login_required
def api_assess():
    data         = request.get_json(silent=True) or {}
    countries    = load_countries()
    country_code = data.get('country_code', '')
    country_info = country_for_score(country_code, countries)
    score        = calculate_eligibility_score(data, countries, country_info)
    risk_level   = determine_risk_level(score, country_code)
    status       = determine_status(score)
    p_types      = countries.get('persecution_types', {})
    persecution  = data.get('persecution_type', '')
    p_type_info  = p_types.get(persecution, {})

    flags, positives = [], []
    if country_info.get('score_modifier', 0) < 0:
        flags.append(f"⚠️ {country_info.get('name','This country')} is a LOW/NO conflict country. Claims require thorough verification.")
    if country_info.get('fraud_risk','') in ['HIGH','VERY HIGH']:
        flags.append(f"🚨 HIGH FRAUD RISK: Applicants from {country_info.get('name','this country')} frequently submit fraudulent claims.")
    if country_info.get('conflict_active', False):
        positives.append(f"✅ Active conflict confirmed in {country_info.get('name','country of origin')}.")
    if country_info.get('unhcr_designated', False):
        positives.append("✅ Country is UNHCR-designated refugee source country.")
    if not p_type_info.get('valid', True):
        flags.append(f"🚨 INELIGIBLE: '{p_type_info.get('label', persecution)}' is NOT a valid asylum ground.")
    if data.get('traveled_through_safe_countries') == '1':
        flags.append("⚠️ SAFE THIRD COUNTRY: Applicant traveled through safe countries without claiming asylum. Claim may be inadmissible.")

    return jsonify(dict(score=score, risk_level=risk_level, recommended_status=status,
                        country_info=country_info, flags=flags, positives=positives,
                        eligibility_recommendation=country_info.get('eligibility_recommendation',''),
                        live_score_note=country_info.get('live_score_note', ''),
                        persecution_valid=p_type_info.get('valid', True),
                        persecution_description=p_type_info.get('description',''),
                        safe_country_rule=countries.get('safe_third_country_rule',{}),
                        convention_criteria=countries.get('asylum_requirements_1951_convention',{})))


@app.route('/api/country/<country_code>')
@login_required
def api_country_info(country_code):
    countries = load_countries()
    country   = countries['countries'].get(country_code.upper())
    if not country:
        return jsonify({'error': 'Country not found'}), 404

    # Try to enrich with live data
    if config.ACLED_CONFIGURED:
        try:
            live = conflict_api.get_live_country_data(country_code.upper())
            if live:
                country = {**country, **live}
        except Exception:
            pass

    return jsonify(country)


# ─────────────────────────────────────────────
# LIVE CONFLICT DATA API
# ─────────────────────────────────────────────
@app.route('/api/conflict/refresh', methods=['POST'])
@login_required
@role_required('Senior Officer')
def refresh_conflict_data():
    if not config.ACLED_CONFIGURED:
        return jsonify({'error': 'ACLED API not configured. Add ACLED_API_KEY to .env file.'}), 400
    results = conflict_api.refresh_all_countries()
    flash(f"Conflict data refreshed: {len(results['success'])} countries updated.", 'success')
    return jsonify(results)


@app.route('/api/conflict/summary')
@login_required
def api_conflict_summary():
    return jsonify(conflict_api.get_conflict_summary())


# ─────────────────────────────────────────────
# REPORTS
# ─────────────────────────────────────────────
@app.route('/reports')
@login_required
def reports():
    conn = get_db()
    stats = {
        'total':               conn.execute("SELECT COUNT(*) FROM applicants").fetchone()[0],
        'approved':            conn.execute("SELECT COUNT(*) FROM applicants WHERE status='Approved'").fetchone()[0],
        'rejected':            conn.execute("SELECT COUNT(*) FROM applicants WHERE status='Rejected'").fetchone()[0],
        'pending':             conn.execute("SELECT COUNT(*) FROM applicants WHERE status LIKE '%Pending%'").fetchone()[0],
        'high_risk':           conn.execute("SELECT COUNT(*) FROM applicants WHERE risk_level IN ('High Risk','Very High Risk')").fetchone()[0],
        'avg_score':           conn.execute("SELECT AVG(eligibility_score) FROM applicants").fetchone()[0] or 0,
        'low_conflict_country':conn.execute("SELECT COUNT(*) FROM applicants WHERE eligibility_score < 40").fetchone()[0],
        'total_interviews':    conn.execute("SELECT COUNT(*) FROM interviews").fetchone()[0],
        'notifications_sent':  conn.execute("SELECT COUNT(*) FROM notifications WHERE sent = 1").fetchone()[0],
    }
    country_breakdown = conn.execute("""
        SELECT country_of_origin, COUNT(*) as total,
               SUM(CASE WHEN status='Approved' THEN 1 ELSE 0 END) as approved,
               SUM(CASE WHEN status='Rejected' THEN 1 ELSE 0 END) as rejected,
               AVG(eligibility_score) as avg_score
        FROM applicants GROUP BY country_of_origin ORDER BY total DESC
    """).fetchall()
    entry_points     = conn.execute("SELECT port_of_entry, COUNT(*) as count FROM applicants WHERE port_of_entry != '' GROUP BY port_of_entry ORDER BY count DESC").fetchall()
    gender_dist      = conn.execute("SELECT gender, COUNT(*) as count FROM applicants GROUP BY gender").fetchall()
    persecution_dist = conn.execute("SELECT persecution_type, COUNT(*) as count FROM applicants WHERE persecution_type != '' GROUP BY persecution_type ORDER BY count DESC").fetchall()
    monthly_trend    = conn.execute("""
        SELECT strftime('%Y-%m', registration_date) as month, COUNT(*) as registered,
               SUM(CASE WHEN status='Approved' THEN 1 ELSE 0 END) as approved
        FROM applicants GROUP BY month ORDER BY month DESC LIMIT 12
    """).fetchall()
    conn.close()
    return render_template('reports.html', stats=stats, country_breakdown=country_breakdown,
                           entry_points=entry_points, gender_dist=gender_dist,
                           persecution_dist=persecution_dist, monthly_trend=monthly_trend)


@app.route('/reports/export.csv')
@login_required
def export_cases_csv():
    """Download the case list. Leave out address, phone, and the claim."""
    conn = get_db()
    rows = conn.execute("""
        SELECT case_number, first_name, last_name, country_of_origin,
               eligibility_score, status, registration_date
        FROM applicants
        ORDER BY registration_date DESC
    """).fetchall()
    conn.close()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(['case_number', 'name', 'country', 'score', 'status', 'registration_date'])
    for row in rows:
        writer.writerow([
            row['case_number'],
            f"{row['first_name']} {row['last_name']}".strip(),
            row['country_of_origin'],
            row['eligibility_score'],
            row['status'],
            (row['registration_date'] or '')[:10],
        ])
    return Response(
        buffer.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=asylum-cases.csv'},
    )


# ─────────────────────────────────────────────
# ALERTS
# ─────────────────────────────────────────────
@app.route('/alerts')
@login_required
def alerts():
    conn = get_db()
    all_alerts = conn.execute("""
        SELECT a.*, ap.first_name, ap.last_name, ap.country_of_origin
        FROM alerts a LEFT JOIN applicants ap ON a.case_number = ap.case_number
        ORDER BY a.created_at DESC
    """).fetchall()
    conn.close()
    return render_template('alerts.html', alerts=all_alerts)


@app.route('/alerts/resolve/<int:alert_id>', methods=['POST'])
@login_required
def resolve_alert(alert_id):
    conn = get_db()
    conn.execute("UPDATE alerts SET resolved = 1 WHERE id = ?", (alert_id,))
    conn.commit()
    conn.close()
    flash('Alert resolved.', 'success')
    return redirect(url_for('alerts'))


# ─────────────────────────────────────────────
# USER MANAGEMENT (Admin/Supervisor only)
# ─────────────────────────────────────────────
@app.route('/audit')
@login_required
@role_required('Admin')
def audit_log():
    officer = request.args.get('officer', '').strip()
    case_number = request.args.get('case', '').strip()
    on_date = _iso_date(request.args.get('date', ''))

    query = "SELECT * FROM case_history WHERE 1=1"
    params = []
    if officer:
        query += " AND officer = ?"
        params.append(officer)
    if case_number:
        query += " AND case_number LIKE ?"
        params.append(f"%{case_number}%")
    if on_date:
        query += " AND date(timestamp) = date(?)"
        params.append(on_date)
    query += " ORDER BY timestamp DESC"

    conn = get_db()
    rows = conn.execute(query, params).fetchall()
    officers = conn.execute(
        "SELECT DISTINCT officer FROM case_history "
        "WHERE officer IS NOT NULL AND officer != '' ORDER BY officer"
    ).fetchall()
    conn.close()
    return render_template(
        'audit.html',
        rows=rows,
        officers=officers,
        filters=dict(officer=officer, case=case_number, date=on_date),
    )


@app.route('/users')
@login_required
@role_required('Supervisor')
def manage_users():
    conn  = get_db()
    users = conn.execute("SELECT * FROM users ORDER BY role, full_name").fetchall()
    conn.close()
    return render_template('users.html', users=users)


@app.route('/users/create', methods=['POST'])
@login_required
@role_required('Admin')
def create_user_route():
    data = request.form.to_dict()
    ok, msg = create_user(
        data.get('username',''), data.get('password',''),
        data.get('full_name',''), data.get('role','Junior Officer'),
        data.get('email',''), data.get('phone',''), data.get('department','')
    )
    flash(msg, 'success' if ok else 'danger')
    return redirect(url_for('manage_users'))


@app.route('/users/<int:user_id>/toggle', methods=['POST'])
@login_required
@role_required('Admin')
def toggle_user(user_id):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user:
        conn.execute("UPDATE users SET active = ? WHERE id = ?",
                     (0 if user['active'] else 1, user_id))
        conn.commit()
    conn.close()
    flash('User status updated.', 'success')
    return redirect(url_for('manage_users'))


@app.route('/users/<int:user_id>/temporary-password', methods=['POST'])
@login_required
@role_required('Admin')
def issue_temporary_password(user_id):
    if user_id == session.get('user_id'):
        flash('Use Change password for your own account.', 'danger')
        return redirect(url_for('manage_users'))
    ok, msg = set_temporary_password(user_id, request.form.get('temporary_password', ''))
    flash(msg, 'success' if ok else 'danger')
    return redirect(url_for('manage_users'))


# ─────────────────────────────────────────────
# DEMO DATA SEEDER
# ─────────────────────────────────────────────
@app.route('/seed-demo-data', methods=['POST'])
@login_required
@role_required('Senior Officer')
def seed_demo_data():
    demo_applicants = [
        dict(first_name='Ahmed',   last_name='Hassan',    nationality='Somali',     country_code='SO', date_of_birth='1990-05-15', gender='Male',   persecution_type='political', reason_for_claim='Al-Shabaab threats', claim_narrative='I was targeted by Al-Shabaab for refusing to join their group and working with the government. My brother was killed and I received death threats. I fled Mogadishu in fear for my life.', date_of_arrival='2026-01-10', port_of_entry='Beit Bridge (ZW)', entry_method='Illegal crossing', traveled_through_safe_countries='1', safe_countries_traveled='Kenya, Tanzania, Zambia, Zimbabwe'),
        dict(first_name='Grace',   last_name='Mutale',    nationality='Zimbabwean', country_code='ZW', date_of_birth='1995-08-20', gender='Female', persecution_type='economic',  reason_for_claim='No jobs in Zimbabwe', claim_narrative='There are no jobs in Zimbabwe and I need to support my family.', date_of_arrival='2026-02-05', port_of_entry='Beit Bridge (ZW)', entry_method='Illegal crossing', traveled_through_safe_countries='0', safe_countries_traveled=''),
        dict(first_name='Ibrahim', last_name='Al-Rashid', nationality='Sudanese',   country_code='SD', date_of_birth='1985-03-12', gender='Male',   persecution_type='race',      reason_for_claim='Fleeing Darfur genocide', claim_narrative='I am from Darfur. RSF forces attacked our village and killed many people including my parents. My ethnicity made us targets. I fled through Egypt first but found no safety.', date_of_arrival='2026-03-18', port_of_entry='OR Tambo International', entry_method='Visa overstay', traveled_through_safe_countries='0', safe_countries_traveled=''),
        dict(first_name='Mary',    last_name='Njoroge',   nationality='Kenyan',     country_code='KE', date_of_birth='1992-11-30', gender='Female', persecution_type='economic',  reason_for_claim='Better opportunities', claim_narrative='I want better work in South Africa.', date_of_arrival='2026-04-02', port_of_entry='Beit Bridge (ZW)', entry_method='Illegal crossing', traveled_through_safe_countries='1', safe_countries_traveled='Tanzania, Zambia, Zimbabwe'),
        dict(first_name='Daniel',  last_name='Uwimana',   nationality='Congolese',  country_code='CD', date_of_birth='1988-07-25', gender='Male',   persecution_type='political', reason_for_claim='Fleeing M23 conflict in DRC', claim_narrative='I am from North Kivu in eastern DRC. M23 rebels took over our area and I witnessed massacres. I was also a local community leader which made me a target. I fled with my wife and two children.', date_of_arrival='2025-12-15', port_of_entry='Lebombo (MZ)', entry_method='Asylum visa', traveled_through_safe_countries='0', safe_countries_traveled='', has_dependants='1', dependants_count=3),
        dict(first_name='Fatima',  last_name='Omar',      nationality='Ethiopian',  country_code='ET', date_of_birth='1998-04-18', gender='Female', persecution_type='political', reason_for_claim='Tigray conflict survivor', claim_narrative='I am Tigrayan. During the Tigray conflict my village was destroyed by federal forces. My father and uncle were killed. I escaped through Sudan.', date_of_arrival='2026-05-20', port_of_entry='Beit Bridge (ZW)', entry_method='Illegal crossing', traveled_through_safe_countries='1', safe_countries_traveled='Sudan, Kenya, Tanzania, Zambia, Zimbabwe'),
        dict(first_name='Jean',    last_name='Nakimana',  nationality='Rwandan',    country_code='RW', date_of_birth='1993-09-05', gender='Male',   persecution_type='economic',  reason_for_claim='Seeking better life', claim_narrative='Rwanda is difficult and I want to find work in South Africa.', date_of_arrival='2026-06-10', port_of_entry='Beit Bridge (ZW)', entry_method='Illegal crossing', traveled_through_safe_countries='1', safe_countries_traveled='Tanzania, Zambia, Zimbabwe'),
    ]

    countries_data = load_countries()
    conn = get_db()
    added = 0
    try:
        conn.execute('BEGIN IMMEDIATE')
        for a in demo_applicants:
            case_number  = next_case_number(conn)
            country_code = a.get('country_code','')
            country_info = country_for_score(country_code, countries_data)
            country_name = country_info.get('name', a.get('nationality',''))
            score        = calculate_eligibility_score({**a, 'country_code': country_code}, countries_data, country_info)
            risk_level   = determine_risk_level(score, country_code)
            status       = determine_status(score)
            conn.execute("""
                INSERT INTO applicants (case_number, first_name, last_name, date_of_birth, gender,
                    nationality, country_of_origin, date_of_arrival, port_of_entry, entry_method,
                    persecution_type, reason_for_claim, claim_narrative,
                    traveled_through_safe_countries, safe_countries_traveled,
                    has_dependants, dependants_count, status, risk_level, eligibility_score)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (case_number, a['first_name'], a['last_name'], a['date_of_birth'], a['gender'],
                  a['nationality'], country_name, a['date_of_arrival'], a['port_of_entry'], a['entry_method'],
                  a['persecution_type'], a['reason_for_claim'], encrypt_field(a['claim_narrative']),
                  1 if a.get('traveled_through_safe_countries')=='1' else 0,
                  a.get('safe_countries_traveled',''),
                  1 if a.get('has_dependants')=='1' else 0, int(a.get('dependants_count',0)),
                  status, risk_level, score))
            added += 1
        conn.commit()
    except Exception as e:
        conn.rollback()
        flash(f'Demo data was not added: {e}', 'danger')
        conn.close()
        return redirect(url_for('dashboard'))
    conn.close()
    flash(f'{added} demo applicants added.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/api/stats')
@login_required
def api_stats():
    conn = get_db()
    data = {
        'total':   conn.execute("SELECT COUNT(*) FROM applicants").fetchone()[0],
        'pending': conn.execute("SELECT COUNT(*) FROM applicants WHERE status LIKE '%Pending%'").fetchone()[0],
        'approved':conn.execute("SELECT COUNT(*) FROM applicants WHERE status='Approved'").fetchone()[0],
        'rejected':conn.execute("SELECT COUNT(*) FROM applicants WHERE status='Rejected'").fetchone()[0],
        'alerts':  conn.execute("SELECT COUNT(*) FROM alerts WHERE resolved=0").fetchone()[0],
    }
    conn.close()
    return jsonify(data)


def prepare_app():
    """Create the database, seed first-run accounts, and retire published passwords."""
    os.makedirs(os.path.join(BASE_DIR, 'data'), exist_ok=True)
    init_db()
    migrate_sensitive_fields()
    seed_default_users()
    flag_published_passwords()


if __name__ == '__main__':
    prepare_app()
    print("\n" + "="*60)
    print("  SA HOME AFFAIRS - ASYLUM SEEKER MANAGEMENT SYSTEM v2.0")
    print("="*60)
    print(f"\n  Open your browser at: http://127.0.0.1:{config.PORT}")
    if config.FLASK_DEBUG:
        print("  [WARN] Debugger is ON. Use this only on your own machine.")
    print("  Press Ctrl+C to stop\n")
    app.run(
        debug=config.FLASK_DEBUG,
        host=os.environ.get('FLASK_HOST', '127.0.0.1'),
        port=config.PORT,
    )
