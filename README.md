# AuraCare

AuraCare is a medical care coordination web application built with **Python**, **Flask**, **PostgreSQL**, **SQLAlchemy**, and **Bootstrap 5**.

## Features & Modules
- **Authentication & Role-Based Access Control:** Secure registration, login, and CSRF-protected logout with `Flask-Login`, hashed passwords, and role protection for **Admin**, **Staff**, and **Patient** accounts.
- **Admin Dashboard & User Management:** Live operational metrics (total patients, active cases, pending quotations, payment totals, upcoming patient arrivals), plus admin-only user role and account status management.
- **Patient Dashboard & Profile Management:** Patients can update their basic profile and emergency contacts and view their own case status, assigned coordinator, quotation, payment summary, documents, and journey timeline.
- **Hospital, Doctor & Specialty Directory:** Staff and admins can add, edit, and view partner hospitals, doctors, and medical specialties, and link them to patient cases.
- **Patient Case Management:** Auto-generated or custom case reference numbers, care coordinator assignment, status tracking, and coordinator notes.
- **Private Medical Document Uploads:** Validated PDF, JPG, and PNG uploads (up to 5 MB) stored privately under `instance/uploads/` (outside `app/static/`) and streamed only to authorized users.
- **Itemized Quotations & PDF Export:** Versioned quotations (`treatment`, `hospital`, `travel`, `accommodation`, `service` charges) with server-side `Decimal` totals, patient approve/reject workflow, and downloadable PDF quotations via `fpdf2`.
- **Journey Coordination & 9-Step Timeline:** Tracks flight, visa assistance, hotel, airport pickup, and local transport alongside a 9-milestone timeline (`Enquiry` through `Follow-up`).
- **Payment Tracking:** Manual payment ledger recording dates, amounts, methods, receipt references, and private receipt files, with automatic `Quotation Total`, `Amount Paid`, and `Remaining Balance` calculation (no payment gateway).

## Technology Stack
- **Backend:** Python 3.13, Flask 3.1, Flask-SQLAlchemy, SQLAlchemy 2.0, Flask-Migrate (Alembic), Flask-Login, Flask-WTF, python-dotenv, fpdf2
- **Database:** PostgreSQL (`psycopg` v3)
- **Frontend:** Jinja2 templates, HTML5, CSS3, Bootstrap 5.3 (CDN)

## Project Structure
```text
AuraCare/
├── app/
│   ├── __init__.py
│   ├── app.py            # Application setup, routes, and error handlers
│   ├── decorators.py     # Role-based access control (@role_required)
│   ├── extensions.py     # SQLAlchemy, Migrate, LoginManager, CSRFProtect
│   ├── forms.py          # WTForms definitions and validators
│   ├── models.py         # SQLAlchemy models and constraints
│   ├── pdf_utils.py      # PDF quotation generator
│   ├── uploads.py        # Magic-byte validation and private file storage
│   ├── static/css/       # Custom blue-and-white healthcare styling
│   └── templates/        # Responsive Jinja2 + Bootstrap 5 templates
├── migrations/           # Alembic database migrations
├── config.py             # Environment-based Flask & upload configuration
├── run.py                # Development server entry point
├── requirements.txt      # Pinned Python dependencies
├── .env.example          # Environment variable template (safe for Git)
└── .gitignore            # Excludes .venv, .env, instance/, __pycache__
```

## Local Setup
1. **Activate the virtual environment and install dependencies:**
   ```powershell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. **Create `.env` from `.env.example`:**
   Copy `.env.example` to `.env` and set your `SECRET_KEY` and PostgreSQL `DB_PASSWORD` for `auracare_db` (`localhost:5432`, user `postgres`). Never commit `.env`.
3. **Apply database migrations:**
   ```powershell
   .\.venv\Scripts\python.exe -m flask --app app.app db upgrade
   ```
4. **Run the application:**
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
   Open `http://127.0.0.1:5000/` in your browser.

## Security Notes
- `.env` and `instance/` (private uploaded documents and payment receipts) are excluded from Git via `.gitignore`.
- Passwords are stored as Werkzeug salted hashes; forms and `POST` actions are protected with Flask-WTF CSRF tokens; session cookies use `HttpOnly` and `SameSite=Lax`.
- Uploaded files are verified by extension, size (`<= 5 MB`), and magic bytes before saving under randomized filenames outside `app/static/`.
