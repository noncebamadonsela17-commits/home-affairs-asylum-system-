# 🦁 SA Home Affairs — Asylum Seeker Management System

> **Republic of South Africa — Department of Home Affairs**  
> A full-stack web application to manage, assess, and track asylum seeker applications.

![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python)
![Flask](https://img.shields.io/badge/Flask-3.0-green?logo=flask)
![SQLite](https://img.shields.io/badge/Database-SQLite-orange?logo=sqlite)
![Status](https://img.shields.io/badge/Status-Active-brightgreen)

---

## 🎯 Problem Statement

South Africa faces a significant challenge with fraudulent asylum seekers — particularly economic migrants from stable countries who falsely claim refugee status. This system helps Home Affairs officers:

- **Capture** complete applicant data at point of registration
- **Automatically assess** whether a country has active conflict or war
- **Score** each claim (0–100) based on international asylum law
- **Flag** fraudulent claims from low-conflict countries instantly
- **Track** cases through the full asylum process

---

## ✨ Features

| Feature | Description |
|---|---|
| 🔐 **Login System** | Role-based access — Admin, Supervisor, Senior Officer, Junior Officer |
| 📝 **Applicant Registration** | Multi-step form capturing all required asylum data |
| 🔍 **Duplicate Detection** | Real-time check for existing applicants with same name/DOB |
| 🌍 **Country Intelligence** | 21+ countries assessed for conflict level, fraud risk, UNHCR status |
| 🤖 **AI Eligibility Scoring** | Automatic 0–100 score based on 1951 Refugee Convention criteria |
| 🚨 **Automated Alerts** | Flags high-risk cases and applicants from stable countries |
| 🎙️ **Interview Scheduler** | Book, manage and track asylum interview appointments |
| 📧 **Email Notifications** | Automatic emails to applicants on status changes |
| 📈 **Reports & Analytics** | Charts, country breakdowns, entry points, fraud statistics |
| 🌐 **Live Conflict APIs** | ACLED + UNHCR API integration for real-time country data |

---

## 🛠️ Tech Stack

```
Backend:     Python 3.12, Flask 3.0
Database:    SQLite (PostgreSQL-ready)
Frontend:    HTML5, CSS3, Vanilla JavaScript
Charts:      Chart.js
APIs:        ACLED (conflict data), UNHCR (refugee data)
Auth:        Werkzeug password hashing, Flask sessions
Email:       SMTP (Gmail compatible)
SMS:         Twilio (optional)
```

---

## 🚀 Getting Started

### Prerequisites
- Python 3.10+ installed
- pip package manager

### Installation

These steps are for a new checkout. Do not copy another person's `.env`, `data/asylum_seekers.db`, or `data/initial_credentials.txt`. Those files are not in Git. This machine gets its own empty database and its own passwords.

```powershell
git clone https://github.com/noncebamadonsela17-commits/home-affairs-asylum-system-.git
cd home-affairs-asylum-system-
git checkout develop
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

On Windows you can double-click `run.bat` instead of the last three commands. That uses the Python already on your PATH.

### Docker

From this folder, these two commands start the app with its own empty database:

```bash
docker compose build
docker compose up
```

Open **http://localhost:5000**. The first start creates the database inside Docker. It does not use the database on your computer. Press Ctrl+C to stop it.

### Access the system
Open your browser and go to: **http://localhost:5000**

### First sign-in

The first run creates an empty case list and four officer accounts. It writes one-time temporary passwords to `data/initial_credentials.txt` on this computer only. Each person must choose a new password before the system will open. Delete that file once every account has signed in.

If `.env` is missing, the app creates one and stores a new `SECRET_KEY` and `DATA_ENCRYPTION_KEY` in it. Leave those keys on this machine. Do not replace them with someone else's keys, or saved cases cannot be read. Email, SMS, and live conflict data are optional. Copy the matching lines from `.env.example` only if you have those accounts.

Do not enter real applicant information until the temporary passwords have been changed.

---

## ⚙️ Configuration (Optional APIs)

Create a `.env` file in the root directory:

```env
# Email Notifications (Gmail)
SMTP_EMAIL=your-email@gmail.com
SMTP_PASSWORD=your-app-password

# Live Conflict Data (register free at acleddata.com)
ACLED_API_KEY=your-key
ACLED_EMAIL=your-email

# SMS (optional - Twilio)
TWILIO_ACCOUNT_SID=your-sid
TWILIO_AUTH_TOKEN=your-token
TWILIO_PHONE_NUMBER=+1234567890
```

---

## 📁 Project Structure

```
home-affairs-asylum-system/
├── app.py              # Main Flask application & all routes
├── database.py         # SQLite schema & DB utilities
├── auth.py             # Authentication & role-based access
├── notifications.py    # Email & SMS notification system
├── conflict_api.py     # ACLED & UNHCR API integration
├── config.py           # Centralized configuration
├── requirements.txt    # Python dependencies
├── run.bat             # Windows one-click launcher
├── data/
│   └── countries.json  # Country conflict intelligence database
├── templates/          # HTML templates (Jinja2)
│   ├── base.html
│   ├── dashboard.html
│   ├── register.html
│   ├── cases.html
│   ├── case_detail.html
│   ├── interviews.html
│   ├── assessment.html
│   ├── reports.html
│   ├── alerts.html
│   ├── users.html
│   └── login.html
└── static/
    └── css/
        └── style.css   # Full custom government theme
```

---

## 🌍 Country Intelligence

The system has built-in intelligence for 21+ countries including:

| Country | Conflict Level | Fraud Risk |
|---|---|---|
| Somalia | 🔴 CRITICAL | — |
| Sudan | 🔴 CRITICAL | — |
| South Sudan | 🔴 CRITICAL | — |
| DRC (Congo) | 🔴 CRITICAL | — |
| Ethiopia | 🟠 HIGH | — |
| Zimbabwe | 🟢 LOW | 🚨 VERY HIGH |
| Kenya | 🟢 LOW | 🚨 HIGH |
| Rwanda | 🟢 LOW | 🚨 VERY HIGH |
| Tanzania | 🟢 VERY LOW | 🚨 VERY HIGH |

---

## ⚖️ Legal Basis

This system is designed in compliance with:
- **Refugees Act 130 of 1998** (South Africa)
- **1951 UN Refugee Convention** and 1967 Protocol
- **UNHCR Guidelines** on international protection
- **Protection of Personal Information Act (POPIA)**

---

## 🤝 Contributing

This project uses a 4-iteration agile approach. See [ITERATIONS.md](ITERATIONS.md) for the full roadmap and ticket breakdown.

1. Fork the repo
2. Create a feature branch: `git checkout -b feature/IT-007-document-upload`
3. Commit your changes: `git commit -m "IT-007: Add document upload feature"`
4. Push and open a Pull Request

---

## 👥 Team

| Developer | GitHub |
|---|---|
| [Your Name] | [@your-username](https://github.com/your-username) |
| [Partner Name] | [@partner-username](https://github.com/partner-username) |

---

## 📄 License

This project is for educational and civic technology purposes.

---

*Built with 🇿🇦 for South Africa*
