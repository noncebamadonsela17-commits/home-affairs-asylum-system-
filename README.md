# Asylum Case Management System

A full-stack web application that helps immigration officers register asylum applicants, assess claims consistently, and track each case from registration to a final decision.

![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python)
![Flask](https://img.shields.io/badge/Flask-3.0-green?logo=flask)
![SQLite](https://img.shields.io/badge/Database-SQLite-orange?logo=sqlite)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker)

> **Student team project.** Built at WeThinkCode_ as a learning and civic-technology project. It is not affiliated with, endorsed by, or used by the South African Department of Home Affairs. Use test data only.

---

## The problem

Asylum offices handle large numbers of applications, often on paper or in spreadsheets. That makes it hard to:

- capture the same information for every applicant
- spot when the same person has applied more than once
- apply the legal criteria consistently from one officer to the next
- see where every case is, and who changed what

This system puts the whole process in one place. It does **not** make decisions. It gives officers a consistent starting point and a clear record, and every decision is made and recorded by a person.

---

## Features

| Feature | What it does |
|---|---|
| **Role-based access** | Four levels: Junior Officer, Senior Officer, Supervisor and Admin. Each level only sees the actions it is allowed to take. |
| **Applicant registration** | A multi-step form that captures identity, travel history, persecution type and the claim narrative, with validation on every field. |
| **Duplicate detection** | Checks in real time for an existing applicant with the same name and date of birth, or the same passport number. |
| **Country conflict data** | Built-in conflict and UNHCR data for 21 countries, with optional live refresh from the ACLED and UNHCR APIs. |
| **Eligibility score** | A rule-based score from 0 to 100 that reflects the 1951 Refugee Convention criteria. It helps officers prioritise cases for review. |
| **Alerts** | Flags cases that need a closer look so a senior officer can review them. |
| **Interview scheduling** | Book, reschedule and track interviews, with email notifications to applicants. |
| **Decisions and appeals** | Senior officers record final decisions; appeals are recorded with a reason. |
| **Document upload** | Attach PDF, JPG or PNG files (up to 5 MB) to a case. |
| **Reports** | Charts by country, entry point and status (Chart.js), plus CSV export. |
| **Audit log** | Every case action is logged with the officer, date and details. Admins can filter it. |

### How the eligibility score works

Each case starts at 50 points. The score then changes based on:

- the conflict level in the country of origin
- whether the type of persecution is recognised under the 1951 Refugee Convention
- whether the applicant has a passport or ID document
- whether they travelled through safe countries first
- whether they have dependants
- how detailed the claim narrative is
- previous asylum applications elsewhere

The result is kept between 0 and 100. **The score is guidance only.** An officer always reviews the case and records the decision.

---

## Security and personal data

The system handles sensitive personal information, so it was designed with South Africa's **Protection of Personal Information Act (POPIA)** in mind:

- **Encrypted fields:** sensitive details such as addresses, contact details, passport numbers, claim narratives, medical details and decision reasons are encrypted in the database (Fernet / `cryptography`). Duplicate checks use a passport fingerprint, so the passport number itself never needs to be decrypted for a search.
- **Passwords:** hashed with Werkzeug, 8 to 128 characters, and every new account must change its temporary password at first sign-in.
- **Secrets:** `SECRET_KEY` and `DATA_ENCRYPTION_KEY` are generated on first run and kept in a local `.env` file that is never committed.
- **Access control:** each route checks the officer's role before it runs.
- **Audit trail:** every change to a case is logged.

---

## Tech stack

| Layer | Tools |
|---|---|
| Backend | Python 3.12, Flask 3.0 |
| Database | SQLite |
| Frontend | HTML, CSS, JavaScript, Jinja2 templates, Chart.js |
| Security | Werkzeug password hashing, Flask sessions, `cryptography` (Fernet) |
| External APIs | ACLED (conflict events), UNHCR (refugee population data) |
| Notifications | SMTP email; SMS via Twilio (optional) |
| Testing | `unittest` |
| Deployment | Docker, Docker Compose |

---

## Getting started

### Prerequisites

- Python 3.10 or newer
- pip
- Docker (optional)

### Run locally

**Linux / macOS**

```bash
git clone https://github.com/noncebamadonsela17-commits/home-affairs-asylum-system-.git
cd home-affairs-asylum-system-
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/noncebamadonsela17-commits/home-affairs-asylum-system-.git
cd home-affairs-asylum-system-
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

On Windows you can also double-click `run.bat`.

Open **http://localhost:5000**.

### Run with Docker

```bash
docker compose build
docker compose up
```

Open **http://localhost:5000**. The database is created inside a Docker volume, separate from any local copy. Press `Ctrl+C` to stop.

### First sign-in

The first run creates an empty database and four officer accounts, one for each role. One-time passwords are written to `data/initial_credentials.txt` on your machine only. Each person must choose a new password before the system opens. Delete that file once every account has signed in.

Each new checkout gets its own database, keys and passwords. Do not copy another person's `.env`, database or credentials file.

---

## Configuration (optional)

Email, SMS and live conflict data are optional. To turn them on, copy the lines you need from `.env.example` into `.env`:

```env
# Email notifications
SMTP_EMAIL=your-email@gmail.com
SMTP_PASSWORD=your-app-password

# Live conflict data (free account at acleddata.com)
ACLED_API_KEY=your-key
ACLED_EMAIL=your-email

# SMS (Twilio)
TWILIO_ACCOUNT_SID=your-sid
TWILIO_AUTH_TOKEN=your-token
TWILIO_PHONE_NUMBER=+1234567890
```

Do not change `DATA_ENCRYPTION_KEY` after cases have been saved, or the encrypted fields can no longer be read.

---

## Running the tests

```bash
python -m unittest discover -s tests
```

The tests cover:

- **Duplicate detection:** the same name and date of birth is a duplicate, a different name is not, and two new cases never get the same case number.
- **Eligibility score:** a claim with a passport and a detailed narrative scores higher than a short claim with no passport.
- **Interviews:** booking an interview does not change the status of an approved case.

---

## Project structure

```
home-affairs-asylum-system-/
├── app.py              # Flask app: routes, scoring, duplicate checks
├── auth.py             # Sign-in, roles and password handling
├── database.py         # SQLite schema, encryption and audit logging
├── config.py           # Settings and first-run key generation
├── conflict_api.py     # ACLED and UNHCR API integration
├── notifications.py    # Email and SMS notifications
├── data/
│   └── countries.json  # Country conflict data and legal criteria
├── templates/          # Jinja2 HTML templates
├── static/css/         # Stylesheet
├── tests/              # Unit tests
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── run.bat             # Windows launcher
```

---

## Legal background

The assessment rules are based on:

- the **Refugees Act 130 of 1998** (South Africa)
- the **1951 UN Refugee Convention** and its 1967 Protocol
- **UNHCR guidelines** on international protection
- the **Protection of Personal Information Act (POPIA)**

---

## Future improvements

- Move from SQLite to PostgreSQL for multi-user deployment
- Add more automated tests and run them in GitHub Actions
- Expand country data beyond 21 countries
- Add multilingual support for applicant-facing messages

---

## Authors

Built together by:

| Developer | GitHub |
|---|---|
| Nonceba Madonsela | [@noncebamadonsela17-commits](https://github.com/noncebamadonsela17-commits) |
| NkanyisoCode | [@nkanyisoCode](https://github.com/nkanyisoCode) |

---

## License

Educational project. Not for use with real applicant data without a proper security review.
