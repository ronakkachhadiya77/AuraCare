from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os
import secrets
import uuid
from urllib.parse import urlsplit
from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from config import Config
from app.extensions import csrf, db, login_manager, migrate

# Create and configure the Flask application
app = Flask(__name__)
app.config.from_object(Config)

# Initialize Flask extensions
db.init_app(app)
migrate.init_app(app, db)
login_manager.init_app(app)
csrf.init_app(app)

# Import models, decorators, and forms after extensions are initialized
from app import models  # noqa: E402
from app.decorators import role_required  # noqa: E402
from app.forms import (  # noqa: E402
    CaseDocumentUploadForm,
    DoctorForm,
    HospitalForm,
    LoginForm,
    PAYMENT_METHOD_CHOICES,
    PatientCaseCreateForm,
    PatientCaseUpdateForm,
    PatientProfileForm,
    PaymentRecordForm,
    RegisterForm,
    SpecialtyForm,
)
from app.models import (  # noqa: E402
    CaseAssignment,
    CaseDocument,
    Doctor,
    Hospital,
    PatientCase,
    PatientJourneyService,
    PatientProfile,
    PaymentRecord,
    Quotation,
    QuotationItem,
    Specialty,
    StaffProfile,
    User,
    utc_now,
)
from app.pdf_utils import generate_quotation_pdf  # noqa: E402
from app.uploads import (  # noqa: E402
    DocumentValidationError,
    resolve_private_document_path,
    save_private_document,
    validate_medical_document,
)

VALID_ROLES = ("admin", "staff", "patient")
VALID_CASE_STATUSES = ("open", "in_progress", "resolved", "closed")
QUOTATION_CATEGORIES = [
    ("treatment", "Treatment"),
    ("hospital", "Hospital"),
    ("travel", "Travel"),
    ("accommodation", "Accommodation"),
    ("service", "Service Charges"),
]
QUOTATION_CATEGORY_KEYS = {key for key, _ in QUOTATION_CATEGORIES}
QUOTATION_CURRENCIES = ("USD", "EUR", "GBP", "INR")
JOURNEY_SERVICES = [
    ("flight", "Flight"),
    ("visa_assistance", "Visa Assistance"),
    ("hotel", "Hotel Accommodation"),
    ("airport_pickup", "Airport Pickup"),
    ("local_transport", "Local Transport"),
]
JOURNEY_STATUSES = [
    ("pending", "Pending"),
    ("in_progress", "In Progress"),
    ("arranged", "Arranged"),
    ("completed", "Completed"),
    ("not_required", "Not Required"),
]
JOURNEY_STATUS_KEYS = {key for key, _ in JOURNEY_STATUSES}
JOURNEY_MILESTONES = [
    ("enquiry", "Enquiry", "Case opened and intake details received."),
    ("medical_review", "Medical Review", "Clinical review and doctor/hospital matching."),
    ("quotation", "Quotation", "Itemized treatment and travel estimate prepared."),
    ("approval", "Approval", "Patient reviews and approves the quotation."),
    ("travel", "Travel", "Flight and medical visa arrangements."),
    ("arrival", "Arrival", "Airport pickup and hotel check-in."),
    ("treatment", "Treatment", "Hospital consultation, procedure, or care."),
    ("discharge", "Discharge", "Hospital discharge and recovery clearance."),
    ("follow_up", "Follow-up", "Post-treatment check-in and recovery support."),
]
MILESTONE_KEYS = [key for key, _, _ in JOURNEY_MILESTONES]


@login_manager.user_loader
def load_user(user_id: str):
    """Load the logged-in user by UUID for Flask-Login sessions."""
    try:
        return db.session.get(User, uuid.UUID(user_id))
    except (ValueError, TypeError):
        return None


def is_safe_redirect_url(target: str) -> bool:
    """Allow redirects only to relative paths on this application."""
    if not target:
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc and target.startswith("/")


@app.route("/")
def home():
    """Render the AuraCare homepage template."""
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    """Register a new patient or staff account with a hashed password."""
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        full_name = form.full_name.data.strip()
        role = form.role.data

        user = User(email=email, role=role)
        user.set_password(form.password.data)

        if role == "staff":
            profile = StaffProfile(user=user, full_name=full_name)
        else:
            profile = PatientProfile(user=user, full_name=full_name)

        try:
            db.session.add_all([user, profile])
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("An account with this email already exists. Please log in.", "danger")
            return render_template("register.html", form=form), 400

        flash("Your AuraCare account has been created! Please sign in.", "success")
        return redirect(url_for("login"))

    status = 400 if request.method == "POST" else 200
    return render_template("register.html", form=form), status


@app.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing user and start a Flask-Login session."""
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email).first()

        if not user or not user.check_password(form.password.data):
            flash("Invalid email or password. Please try again.", "danger")
            return render_template("login.html", form=form), 401

        if not user.is_active:
            flash("Your account is currently inactive. Please contact support.", "warning")
            return render_template("login.html", form=form), 403

        login_user(user, remember=form.remember_me.data)
        flash(f"Welcome back, {user.display_name}!", "success")

        next_page = request.args.get("next", "")
        if is_safe_redirect_url(next_page):
            return redirect(next_page)
        return redirect(url_for("home"))

    status = 400 if request.method == "POST" else 200
    return render_template("login.html", form=form), status


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    """End the current user's session."""
    logout_user()
    flash("You have been logged out safely.", "info")
    return redirect(url_for("home"))


def clean_optional(value: str | None) -> str | None:
    """Strip optional form text and store blank strings as None."""
    cleaned = (value or "").strip()
    return cleaned or None


def get_assigned_patients_query(staff_profile: StaffProfile):
    """Return a query of distinct patients actively assigned to a staff member."""
    return (
        PatientProfile.query.join(PatientCase, PatientCase.patient_id == PatientProfile.id)
        .join(CaseAssignment, CaseAssignment.case_id == PatientCase.id)
        .filter(
            CaseAssignment.staff_id == staff_profile.id,
            CaseAssignment.status != "reassigned",
        )
        .distinct()
        .order_by(PatientProfile.full_name.asc())
    )


def get_assigned_cases_for_patient(user: User, patient_id) -> list[PatientCase]:
    """Return cases a user is permitted to see for a given patient."""
    if user.is_admin:
        return (
            PatientCase.query.filter_by(patient_id=patient_id)
            .order_by(PatientCase.created_at.desc())
            .all()
        )
    if not user.staff_profile:
        return []
    return (
        PatientCase.query.join(CaseAssignment, CaseAssignment.case_id == PatientCase.id)
        .filter(
            PatientCase.patient_id == patient_id,
            CaseAssignment.staff_id == user.staff_profile.id,
            CaseAssignment.status != "reassigned",
        )
        .order_by(PatientCase.created_at.desc())
        .all()
    )


def render_patient_dashboard():
    """Render the logged-in patient's own dashboard (strictly scoped to self)."""
    profile = current_user.patient_profile
    cases = (
        PatientCase.query.filter_by(patient_id=profile.id)
        .order_by(PatientCase.updated_at.desc())
        .all()
        if profile
        else []
    )

    selected_case = None
    requested_case_id = (request.args.get("case_id") or "").strip()
    if requested_case_id:
        try:
            case_uuid = uuid.UUID(requested_case_id)
        except ValueError:
            abort(404)
        candidate = db.get_or_404(PatientCase, case_uuid)
        if not profile or candidate.patient_id != profile.id:
            abort(403)
        selected_case = candidate
    elif cases:
        selected_case = cases[0]

    context = {
        "profile": profile,
        "cases": cases,
        "selected_case": selected_case,
        "doc_form": CaseDocumentUploadForm(),
    }
    if selected_case:
        context.update(case_detail_extra_context(selected_case))
        context["coordinator"] = selected_case.assigned_coordinator
        context["active_quote"] = context["payment_summary"]["active_quote"]

    return render_template("patient_dashboard.html", **context)


@app.route("/patient")
@role_required("patient", "staff", "admin")
def patient_portal():
    """Render the patient dashboard for patients, or account overview for staff/admin."""
    if current_user.is_patient:
        return render_patient_dashboard()
    return render_template("patient_portal.html")


@app.route("/patient/dashboard")
@role_required("patient")
def patient_dashboard():
    """Patient-only dashboard showing only the patient's own care information."""
    return render_patient_dashboard()


@app.route("/patient/profile", methods=["GET", "POST"])
@role_required("patient")
def patient_profile():
    """Allow the logged-in patient to view and update only their own profile."""
    profile = current_user.patient_profile
    form = PatientProfileForm(obj=profile)

    if form.validate_on_submit():
        if profile is None:
            profile = PatientProfile(user_id=current_user.id, full_name="")
            db.session.add(profile)

        profile.full_name = form.full_name.data.strip()
        profile.date_of_birth = form.date_of_birth.data
        profile.gender = clean_optional(form.gender.data)
        profile.phone = clean_optional(form.phone.data)
        profile.blood_group = clean_optional(form.blood_group.data)
        profile.emergency_contact_name = clean_optional(form.emergency_contact_name.data)
        profile.emergency_contact_phone = clean_optional(form.emergency_contact_phone.data)

        db.session.commit()
        flash("Your patient profile has been updated.", "success")
        return redirect(url_for("patient_profile"))

    status = 400 if request.method == "POST" else 200
    return render_template("patient_profile.html", form=form, profile=profile), status


def generate_case_number() -> str:
    """Generate a unique human-readable case reference number."""
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    while True:
        candidate = f"AC-{date_part}-{secrets.token_hex(2).upper()}"
        if not PatientCase.query.filter_by(case_number=candidate).first():
            return candidate


def resolve_fk_id(model, raw_value: str | None):
    """Parse a UUID string and verify the referenced record exists."""
    if not raw_value:
        return None
    try:
        parsed = uuid.UUID(raw_value)
    except ValueError:
        return None
    record = db.session.get(model, parsed)
    return record.id if record else None


def populate_doctor_form_choices(form: DoctorForm) -> None:
    """Populate hospital and specialty dropdown choices for DoctorForm."""
    hospitals = Hospital.query.order_by(Hospital.name.asc()).all()
    specialties = Specialty.query.order_by(Specialty.name.asc()).all()
    form.hospital_id.choices = [("", "Unassigned")] + [
        (str(h.id), f"{h.name} ({h.city})") for h in hospitals
    ]
    form.specialty_id.choices = [("", "Unassigned")] + [
        (str(s.id), s.name) for s in specialties
    ]


def populate_case_form_choices(
    form, include_patients: bool = False, current_case: PatientCase | None = None
) -> None:
    """Populate coordinator, hospital, doctor, and patient dropdown options."""
    staff_members = (
        StaffProfile.query.join(User, User.id == StaffProfile.user_id)
        .filter(User.is_active.is_(True))
        .order_by(StaffProfile.full_name.asc())
        .all()
    )
    if current_case and current_case.assigned_coordinator:
        coord = current_case.assigned_coordinator
        if all(s.id != coord.id for s in staff_members):
            staff_members.append(coord)

    form.coordinator_id.choices = [("", "Unassigned")] + [
        (str(s.id), f"{s.full_name} ({s.staff_type.title()})") for s in staff_members
    ]

    hospitals = Hospital.query.filter_by(is_active=True).order_by(Hospital.name.asc()).all()
    if current_case and current_case.hospital and all(h.id != current_case.hospital_id for h in hospitals):
        hospitals.append(current_case.hospital)

    form.hospital_id.choices = [("", "Not assigned")] + [
        (str(h.id), f"{h.name} ({h.city})" + ("" if h.is_active else " [Inactive]"))
        for h in hospitals
    ]

    doctors = Doctor.query.filter_by(is_active=True).order_by(Doctor.full_name.asc()).all()
    if current_case and current_case.doctor and all(d.id != current_case.doctor_id for d in doctors):
        doctors.append(current_case.doctor)

    form.doctor_id.choices = [("", "Not assigned")] + [
        (
            str(d.id),
            f"{d.full_name}"
            + (f" — {d.specialty.name}" if d.specialty else "")
            + (f" ({d.hospital.name})" if d.hospital else "")
            + ("" if d.is_active else " [Inactive]"),
        )
        for d in doctors
    ]

    if include_patients:
        patients = PatientProfile.query.order_by(PatientProfile.full_name.asc()).all()
        form.patient_id.choices = [("", "Select a patient...")] + [
            (str(p.id), p.full_name) for p in patients
        ]


def sync_case_coordinator(case: PatientCase, coordinator_id_str: str | None) -> None:
    """Assign or reassign the primary care coordinator on a case."""
    selected_staff_id = None
    if coordinator_id_str:
        try:
            selected_staff_id = uuid.UUID(coordinator_id_str)
        except ValueError:
            selected_staff_id = None

    for assignment in case.assignments:
        if assignment.staff_id != selected_staff_id and assignment.status == "active":
            assignment.status = "reassigned"

    if selected_staff_id is None:
        return

    staff = db.session.get(StaffProfile, selected_staff_id)
    if not staff:
        return

    existing = CaseAssignment.query.filter_by(
        case_id=case.id,
        staff_id=staff.id,
    ).first()
    if existing:
        existing.status = "active"
        existing.assignment_role = "primary"
        existing.assigned_at = utc_now()
    else:
        db.session.add(
            CaseAssignment(
                case_id=case.id,
                staff_id=staff.id,
                assignment_role="primary",
                status="active",
            )
        )


def get_staff_cases_query(user: User):
    """Return cases visible to the given staff or admin user."""
    if user.is_admin:
        return PatientCase.query.order_by(PatientCase.updated_at.desc())

    conditions = [PatientCase.created_by_id == user.id]
    if user.staff_profile:
        assigned_case_ids = (
            db.session.query(CaseAssignment.case_id)
            .filter(
                CaseAssignment.staff_id == user.staff_profile.id,
                CaseAssignment.status != "reassigned",
            )
        )
        conditions.append(PatientCase.id.in_(assigned_case_ids))

    return PatientCase.query.filter(or_(*conditions)).order_by(PatientCase.updated_at.desc())


def staff_can_access_case(user: User, case: PatientCase) -> bool:
    """Return True when an admin or assigned/creator staff user may access a case."""
    if user.is_admin:
        return True
    if case.created_by_id == user.id:
        return True
    if user.staff_profile:
        return any(
            a.staff_id == user.staff_profile.id and a.status != "reassigned"
            for a in case.assignments
        )
    return False


@app.route("/staff")
@role_required("staff", "admin")
def staff_portal():
    """Staff and Admin care coordination overview page."""
    case_count = get_staff_cases_query(current_user).count()
    if current_user.is_admin:
        patient_count = PatientProfile.query.count()
    elif current_user.staff_profile:
        patient_count = get_assigned_patients_query(current_user.staff_profile).count()
    else:
        patient_count = 0

    return render_template(
        "staff_portal.html",
        case_count=case_count,
        patient_count=patient_count,
        hospital_count=Hospital.query.count(),
        doctor_count=Doctor.query.count(),
        specialty_count=Specialty.query.count(),
    )


@app.route("/patient/cases")
@role_required("patient")
def patient_cases():
    """Allow a patient to view only their own care cases."""
    profile = current_user.patient_profile
    cases = (
        PatientCase.query.filter_by(patient_id=profile.id)
        .order_by(PatientCase.updated_at.desc())
        .all()
        if profile
        else []
    )
    return render_template("patient_cases.html", cases=cases)


def advance_milestone_if_earlier(case: PatientCase, target_stage: str) -> None:
    """Advance a case's milestone forward without rolling back later stages."""
    if target_stage not in MILESTONE_KEYS:
        return
    current_stage = case.milestone_stage if case.milestone_stage in MILESTONE_KEYS else "enquiry"
    if MILESTONE_KEYS.index(target_stage) > MILESTONE_KEYS.index(current_stage):
        case.milestone_stage = target_stage


def build_timeline_steps(case: PatientCase) -> tuple[list[dict], int]:
    """Return ordered milestone dicts marked completed, current, or upcoming."""
    current_stage = case.milestone_stage if case.milestone_stage in MILESTONE_KEYS else "enquiry"
    current_idx = MILESTONE_KEYS.index(current_stage)
    all_done = case.status == "closed" and current_stage == "follow_up"

    steps = []
    completed_count = 0
    for idx, (key, title, summary) in enumerate(JOURNEY_MILESTONES):
        if all_done or idx < current_idx:
            state = "completed"
            completed_count += 1
        elif idx == current_idx:
            state = "current"
        else:
            state = "upcoming"
        steps.append(
            {
                "number": idx + 1,
                "key": key,
                "title": title,
                "summary": summary,
                "state": state,
            }
        )
    return steps, completed_count


def get_case_payment_summary(case: PatientCase) -> dict:
    """Calculate quotation total, amount paid, and remaining balance for a case."""
    approved_quote = next((q for q in case.quotations if q.status == "approved"), None)
    pending_quote = next((q for q in case.quotations if q.status == "pending"), None)
    active_quote = approved_quote or pending_quote or (case.quotations[0] if case.quotations else None)

    quotation_total = active_quote.total_amount if active_quote else Decimal("0.00")
    currency = (
        active_quote.currency
        if active_quote
        else (case.payments[0].currency if case.payments else "USD")
    )
    amount_paid = sum((p.amount for p in case.payments), Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    remaining_balance = max(quotation_total - amount_paid, Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    overpaid_amount = max(amount_paid - quotation_total, Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    if not active_quote and amount_paid == 0:
        payment_status = "No Quotation"
    elif amount_paid == 0:
        payment_status = "Unpaid"
    elif amount_paid < quotation_total:
        payment_status = "Partially Paid"
    else:
        payment_status = "Paid in Full"

    return {
        "active_quote": active_quote,
        "currency": currency,
        "quotation_total": quotation_total,
        "amount_paid": amount_paid,
        "remaining_balance": remaining_balance,
        "overpaid_amount": overpaid_amount,
        "payment_status": payment_status,
    }


def case_detail_extra_context(case: PatientCase) -> dict:
    """Return shared journey, timeline, and payment context for case views."""
    timeline_steps, timeline_completed = build_timeline_steps(case)
    return {
        "journey_rows": build_journey_rows(case),
        "timeline_steps": timeline_steps,
        "timeline_completed": timeline_completed,
        "payment_summary": get_case_payment_summary(case),
    }


@app.route("/patient/cases/<uuid:case_id>")
@role_required("patient")
def patient_case_detail(case_id):
    """Allow a patient to view details of their own case only."""
    case = db.get_or_404(PatientCase, case_id)
    profile = current_user.patient_profile
    if not profile or case.patient_id != profile.id:
        abort(403)
    return render_template(
        "patient_case_detail.html",
        case=case,
        doc_form=CaseDocumentUploadForm(),
        **case_detail_extra_context(case),
    )


@app.route("/staff/cases")
@role_required("staff", "admin")
def staff_cases():
    """List patient cases accessible to the current staff or admin user."""
    status_filter = (request.args.get("status") or "").strip().lower()
    query = get_staff_cases_query(current_user)
    if status_filter in VALID_CASE_STATUSES:
        query = query.filter(PatientCase.status == status_filter)
    cases = query.all()
    return render_template(
        "staff_cases.html",
        cases=cases,
        status_filter=status_filter,
        valid_statuses=VALID_CASE_STATUSES,
    )


@app.route("/staff/cases/new", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_create_case():
    """Create a new patient case and optionally assign a coordinator."""
    form = PatientCaseCreateForm()
    populate_case_form_choices(form, include_patients=True)

    if request.method == "GET" and current_user.staff_profile:
        form.coordinator_id.data = str(current_user.staff_profile.id)

    if form.validate_on_submit():
        try:
            patient_uuid = uuid.UUID(form.patient_id.data)
        except ValueError:
            patient_uuid = None
        patient = db.session.get(PatientProfile, patient_uuid) if patient_uuid else None
        if not patient:
            form.patient_id.errors.append("Selected patient was not found.")
            return render_template("staff_case_form.html", form=form, is_edit=False), 400

        case_number = (form.case_number.data or "").strip().upper() or generate_case_number()
        status_value = form.status.data

        case = PatientCase(
            case_number=case_number,
            patient_id=patient.id,
            created_by_id=current_user.id,
            hospital_id=resolve_fk_id(Hospital, form.hospital_id.data),
            doctor_id=resolve_fk_id(Doctor, form.doctor_id.data),
            title=form.title.data.strip(),
            description=clean_optional(form.description.data),
            status=status_value,
            priority=form.priority.data,
            notes=clean_optional(form.notes.data),
            closed_at=utc_now() if status_value == "closed" else None,
        )
        db.session.add(case)
        db.session.flush()

        sync_case_coordinator(case, form.coordinator_id.data)
        if case.hospital_id or case.doctor_id or case.assigned_coordinator:
            advance_milestone_if_earlier(case, "medical_review")
        if status_value in ("resolved", "closed"):
            advance_milestone_if_earlier(case, "follow_up")
        db.session.commit()

        flash(f"Case {case.case_number} created successfully.", "success")
        return redirect(url_for("staff_case_detail", case_id=case.id))

    status_code = 400 if request.method == "POST" else 200
    return render_template("staff_case_form.html", form=form, is_edit=False), status_code


@app.route("/staff/cases/<uuid:case_id>", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_case_detail(case_id):
    """View and update a patient case's status, notes, and coordinator."""
    case = db.get_or_404(PatientCase, case_id)
    if not staff_can_access_case(current_user, case):
        abort(403)

    form = PatientCaseUpdateForm(obj=case)
    populate_case_form_choices(form, include_patients=False, current_case=case)

    if request.method == "GET":
        coordinator = case.assigned_coordinator
        form.coordinator_id.data = str(coordinator.id) if coordinator else ""
        form.hospital_id.data = str(case.hospital_id) if case.hospital_id else ""
        form.doctor_id.data = str(case.doctor_id) if case.doctor_id else ""

    if form.validate_on_submit():
        new_status = form.status.data
        case.title = form.title.data.strip()
        case.description = clean_optional(form.description.data)
        case.hospital_id = resolve_fk_id(Hospital, form.hospital_id.data)
        case.doctor_id = resolve_fk_id(Doctor, form.doctor_id.data)
        case.status = new_status
        case.priority = form.priority.data
        case.notes = clean_optional(form.notes.data)
        if new_status == "closed" and case.closed_at is None:
            case.closed_at = utc_now()
        elif new_status != "closed":
            case.closed_at = None

        sync_case_coordinator(case, form.coordinator_id.data)
        if case.hospital_id or case.doctor_id or case.assigned_coordinator or new_status == "in_progress":
            advance_milestone_if_earlier(case, "medical_review")
        if new_status in ("resolved", "closed"):
            advance_milestone_if_earlier(case, "follow_up")
        db.session.commit()

        flash(f"Case {case.case_number} updated.", "success")
        if not staff_can_access_case(current_user, case):
            return redirect(url_for("staff_cases"))
        return redirect(url_for("staff_case_detail", case_id=case.id))

    status_code = 400 if request.method == "POST" else 200
    return render_template(
        "staff_case_form.html",
        form=form,
        case=case,
        is_edit=True,
        doc_form=CaseDocumentUploadForm(),
        **case_detail_extra_context(case),
    ), status_code


def user_can_access_case(user: User, case: PatientCase) -> bool:
    """Return True if the user is authorized to view or upload case documents."""
    if not user.is_authenticated or not user.is_active:
        return False
    if user.is_admin:
        return True
    if user.is_staff:
        return staff_can_access_case(user, case)
    if user.is_patient:
        return bool(user.patient_profile and case.patient_id == user.patient_profile.id)
    return False


def process_document_upload(case: PatientCase, redirect_url: str, template_name: str, context: dict):
    """Validate and privately store an uploaded medical document on a case."""
    doc_form = CaseDocumentUploadForm()
    if not doc_form.validate_on_submit():
        return render_template(template_name, doc_form=doc_form, **context), 400

    try:
        clean_name, ext, mime_type, file_size = validate_medical_document(
            doc_form.document.data,
            app.config["MAX_DOCUMENT_SIZE"],
        )
    except DocumentValidationError as exc:
        doc_form.document.errors.append(str(exc))
        return render_template(template_name, doc_form=doc_form, **context), 400

    stored_filename = save_private_document(
        doc_form.document.data,
        app.config["UPLOAD_FOLDER"],
        ext,
    )
    document = CaseDocument(
        case_id=case.id,
        uploaded_by_id=current_user.id,
        title=clean_optional(doc_form.title.data),
        original_filename=clean_name,
        stored_filename=stored_filename,
        mime_type=mime_type,
        file_size=file_size,
    )
    try:
        db.session.add(document)
        advance_milestone_if_earlier(case, "medical_review")
        db.session.commit()
    except Exception:
        db.session.rollback()
        saved_path = resolve_private_document_path(app.config["UPLOAD_FOLDER"], stored_filename)
        if os.path.exists(saved_path):
            os.remove(saved_path)
        raise

    flash(f"Document '{clean_name}' uploaded securely.", "success")
    return redirect(redirect_url)


@app.route("/staff/cases/<uuid:case_id>/documents", methods=["POST"])
@role_required("staff", "admin")
def staff_upload_case_document(case_id):
    """Upload a medical document to a case accessible by staff or admin."""
    case = db.get_or_404(PatientCase, case_id)
    if not staff_can_access_case(current_user, case):
        abort(403)

    form = PatientCaseUpdateForm(obj=case)
    populate_case_form_choices(form, include_patients=False, current_case=case)
    coordinator = case.assigned_coordinator
    form.coordinator_id.data = str(coordinator.id) if coordinator else ""
    form.hospital_id.data = str(case.hospital_id) if case.hospital_id else ""
    form.doctor_id.data = str(case.doctor_id) if case.doctor_id else ""

    return process_document_upload(
        case=case,
        redirect_url=url_for("staff_case_detail", case_id=case.id),
        template_name="staff_case_form.html",
        context={
            "form": form,
            "case": case,
            "is_edit": True,
            **case_detail_extra_context(case),
        },
    )


@app.route("/patient/cases/<uuid:case_id>/documents", methods=["POST"])
@role_required("patient")
def patient_upload_case_document(case_id):
    """Allow a patient to upload a medical document only to their own case."""
    case = db.get_or_404(PatientCase, case_id)
    profile = current_user.patient_profile
    if not profile or case.patient_id != profile.id:
        abort(403)

    return process_document_upload(
        case=case,
        redirect_url=url_for("patient_case_detail", case_id=case.id),
        template_name="patient_case_detail.html",
        context={"case": case, **case_detail_extra_context(case)},
    )


def stream_private_file(stored_filename: str, original_filename: str, mime_type: str, as_attachment: bool):
    """Resolve and stream a private upload safely with nosniff header."""
    try:
        file_path = resolve_private_document_path(
            app.config["UPLOAD_FOLDER"],
            stored_filename,
        )
    except ValueError:
        abort(404)

    if not os.path.isfile(file_path):
        abort(404)

    response = send_file(
        file_path,
        mimetype=mime_type,
        as_attachment=as_attachment,
        download_name=original_filename,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def serve_case_document(doc_id, as_attachment: bool):
    """Authorize access and stream a private medical document safely."""
    document = db.get_or_404(CaseDocument, doc_id)
    if not user_can_access_case(current_user, document.case):
        abort(403)
    return stream_private_file(
        document.stored_filename,
        document.original_filename,
        document.mime_type,
        as_attachment,
    )


@app.route("/cases/documents/<uuid:doc_id>")
@login_required
def view_case_document(doc_id):
    """View an authorized medical document inline."""
    return serve_case_document(doc_id, as_attachment=False)


@app.route("/cases/documents/<uuid:doc_id>/download")
@login_required
def download_case_document(doc_id):
    """Download an authorized medical document as an attachment."""
    return serve_case_document(doc_id, as_attachment=True)


@app.route("/staff/patients")
@role_required("staff", "admin")
def staff_patients():
    """List assigned patient profiles for staff, or all patients for admins."""
    if current_user.is_admin:
        patients = PatientProfile.query.order_by(PatientProfile.full_name.asc()).all()
    elif current_user.staff_profile:
        patients = get_assigned_patients_query(current_user.staff_profile).all()
    else:
        patients = []
    return render_template("staff_patients.html", patients=patients)


@app.route("/staff/patients/<uuid:patient_id>")
@role_required("staff", "admin")
def staff_patient_detail(patient_id):
    """View a patient's profile only if the user is admin or assigned staff."""
    patient = db.get_or_404(PatientProfile, patient_id)
    assigned_cases = get_assigned_cases_for_patient(current_user, patient.id)

    if not current_user.is_admin and not assigned_cases:
        abort(403)

    return render_template(
        "staff_patient_detail.html",
        patient=patient,
        assigned_cases=assigned_cases,
    )


@app.route("/admin")
@app.route("/admin/dashboard")
@role_required("admin")
def admin_dashboard():
    """Admin-only executive dashboard with key AuraCare metrics and navigation."""
    now = utc_now()
    total_patients = PatientProfile.query.count()
    active_cases_count = PatientCase.query.filter(
        PatientCase.status.in_(("open", "in_progress"))
    ).count()
    total_cases_count = PatientCase.query.count()
    pending_quotations_count = Quotation.query.filter_by(status="pending").count()
    payment_count = PaymentRecord.query.count()
    payments_by_currency = (
        db.session.query(
            PaymentRecord.currency,
            func.coalesce(func.sum(PaymentRecord.amount), 0),
        )
        .group_by(PaymentRecord.currency)
        .order_by(PaymentRecord.currency.asc())
        .all()
    )

    upcoming_arrivals_query = (
        PatientJourneyService.query.join(
            PatientCase, PatientCase.id == PatientJourneyService.case_id
        )
        .filter(
            PatientJourneyService.service_type.in_(("flight", "airport_pickup", "hotel")),
            PatientJourneyService.scheduled_at.isnot(None),
            PatientJourneyService.scheduled_at >= now,
            PatientJourneyService.status != "not_required",
        )
        .order_by(PatientJourneyService.scheduled_at.asc())
    )
    upcoming_arrivals_count = upcoming_arrivals_query.count()
    upcoming_arrivals = upcoming_arrivals_query.limit(8).all()

    recent_cases = (
        PatientCase.query.filter(PatientCase.status.in_(("open", "in_progress")))
        .order_by(PatientCase.updated_at.desc())
        .limit(5)
        .all()
    )
    recent_payments = (
        PaymentRecord.query.order_by(
            PaymentRecord.payment_date.desc(),
            PaymentRecord.created_at.desc(),
        )
        .limit(5)
        .all()
    )

    return render_template(
        "admin_dashboard.html",
        total_patients=total_patients,
        active_cases_count=active_cases_count,
        total_cases_count=total_cases_count,
        pending_quotations_count=pending_quotations_count,
        payment_count=payment_count,
        payments_by_currency=payments_by_currency,
        upcoming_arrivals_count=upcoming_arrivals_count,
        upcoming_arrivals=upcoming_arrivals,
        recent_cases=recent_cases,
        recent_payments=recent_payments,
        hospital_count=Hospital.query.count(),
        doctor_count=Doctor.query.count(),
        user_count=User.query.count(),
        service_labels=dict(JOURNEY_SERVICES),
        journey_status_labels=dict(JOURNEY_STATUSES),
        method_labels=dict(PAYMENT_METHOD_CHOICES),
    )


@app.route("/staff/quotations")
@role_required("staff", "admin")
def staff_quotations():
    """List quotations across accessible patient cases."""
    status_filter = (request.args.get("status") or "").strip().lower()
    valid_quote_statuses = ("pending", "approved", "rejected", "superseded")

    if current_user.is_admin:
        query = Quotation.query
    else:
        accessible_case_ids = get_staff_cases_query(current_user).with_entities(PatientCase.id)
        query = Quotation.query.filter(Quotation.case_id.in_(accessible_case_ids))

    if status_filter in valid_quote_statuses:
        query = query.filter(Quotation.status == status_filter)

    quotations = query.order_by(Quotation.created_at.desc()).all()
    return render_template(
        "staff_quotations.html",
        quotations=quotations,
        status_filter=status_filter,
        valid_statuses=valid_quote_statuses,
    )


@app.route("/staff/services")
@role_required("staff", "admin")
def staff_services():
    """List patient journey and logistics services across accessible cases."""
    service_filter = (request.args.get("service_type") or "").strip().lower()
    status_filter = (request.args.get("status") or "").strip().lower()

    if current_user.is_admin:
        query = PatientJourneyService.query
    else:
        accessible_case_ids = get_staff_cases_query(current_user).with_entities(PatientCase.id)
        query = PatientJourneyService.query.filter(
            PatientJourneyService.case_id.in_(accessible_case_ids)
        )

    service_keys = {k for k, _ in JOURNEY_SERVICES}
    if service_filter in service_keys:
        query = query.filter(PatientJourneyService.service_type == service_filter)
    if status_filter in JOURNEY_STATUS_KEYS:
        query = query.filter(PatientJourneyService.status == status_filter)

    services = query.order_by(
        PatientJourneyService.scheduled_at.asc().nulls_last(),
        PatientJourneyService.updated_at.desc(),
    ).all()
    return render_template(
        "staff_services.html",
        services=services,
        service_filter=service_filter,
        status_filter=status_filter,
        journey_services=JOURNEY_SERVICES,
        journey_statuses=JOURNEY_STATUSES,
        service_labels=dict(JOURNEY_SERVICES),
        status_labels=dict(JOURNEY_STATUSES),
    )


@app.route("/admin/users")
@role_required("admin")
def admin_users():
    """Admin-only user management page."""
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template("admin_users.html", users=users, valid_roles=VALID_ROLES)


@app.route("/admin/users/<uuid:user_id>/role", methods=["POST"])
@role_required("admin")
def admin_update_user_role(user_id):
    """Allow an admin to update another user's role."""
    user = db.get_or_404(User, user_id)
    new_role = (request.form.get("role") or "").strip().lower()

    if new_role not in VALID_ROLES:
        flash("Invalid role selected.", "danger")
        return redirect(url_for("admin_users"))

    if user.id == current_user.id and new_role != "admin":
        flash("You cannot remove your own admin role.", "warning")
        return redirect(url_for("admin_users"))

    user.role = new_role
    db.session.commit()
    flash(f"Updated {user.email} to role '{new_role.title()}'.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/<uuid:user_id>/toggle-active", methods=["POST"])
@role_required("admin")
def admin_toggle_user_active(user_id):
    """Allow an admin to activate or deactivate another user's account."""
    user = db.get_or_404(User, user_id)

    if user.id == current_user.id:
        flash("You cannot deactivate your own active admin session.", "warning")
        return redirect(url_for("admin_users"))

    user.is_active = not user.is_active
    db.session.commit()
    state_label = "activated" if user.is_active else "deactivated"
    flash(f"Account {user.email} has been {state_label}.", "info")
    return redirect(url_for("admin_users"))


@app.route("/staff/specialties")
@role_required("staff", "admin")
def staff_specialties():
    """List all medical specialties."""
    specialties = Specialty.query.order_by(Specialty.name.asc()).all()
    return render_template("specialties.html", specialties=specialties)


@app.route("/staff/specialties/new", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_create_specialty():
    """Add a new medical specialty."""
    form = SpecialtyForm()
    if form.validate_on_submit():
        specialty = Specialty(
            name=form.name.data.strip(),
            description=clean_optional(form.description.data),
            is_active=form.is_active.data,
        )
        db.session.add(specialty)
        db.session.commit()
        flash(f"Specialty '{specialty.name}' added.", "success")
        return redirect(url_for("staff_specialties"))

    status_code = 400 if request.method == "POST" else 200
    return render_template("specialty_form.html", form=form, is_edit=False), status_code


@app.route("/staff/specialties/<uuid:specialty_id>/edit", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_edit_specialty(specialty_id):
    """Edit an existing medical specialty."""
    specialty = db.get_or_404(Specialty, specialty_id)
    form = SpecialtyForm(obj=specialty, current_id=specialty.id)
    if form.validate_on_submit():
        specialty.name = form.name.data.strip()
        specialty.description = clean_optional(form.description.data)
        specialty.is_active = form.is_active.data
        db.session.commit()
        flash(f"Specialty '{specialty.name}' updated.", "success")
        return redirect(url_for("staff_specialties"))

    status_code = 400 if request.method == "POST" else 200
    return render_template(
        "specialty_form.html",
        form=form,
        specialty=specialty,
        is_edit=True,
    ), status_code


@app.route("/staff/hospitals")
@role_required("staff", "admin")
def staff_hospitals():
    """List all hospitals in AuraCare."""
    hospitals = Hospital.query.order_by(Hospital.name.asc()).all()
    return render_template("hospitals.html", hospitals=hospitals)


@app.route("/staff/hospitals/new", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_create_hospital():
    """Add a new hospital."""
    form = HospitalForm()
    if form.validate_on_submit():
        hospital = Hospital(
            name=form.name.data.strip(),
            city=form.city.data.strip(),
            address=clean_optional(form.address.data),
            phone=clean_optional(form.phone.data),
            email=clean_optional(form.email.data.lower() if form.email.data else None),
            is_active=form.is_active.data,
        )
        db.session.add(hospital)
        db.session.commit()
        flash(f"Hospital '{hospital.name}' added.", "success")
        return redirect(url_for("staff_hospitals"))

    status_code = 400 if request.method == "POST" else 200
    return render_template("hospital_form.html", form=form, is_edit=False), status_code


@app.route("/staff/hospitals/<uuid:hospital_id>/edit", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_edit_hospital(hospital_id):
    """Edit an existing hospital."""
    hospital = db.get_or_404(Hospital, hospital_id)
    form = HospitalForm(obj=hospital, current_id=hospital.id)
    if form.validate_on_submit():
        hospital.name = form.name.data.strip()
        hospital.city = form.city.data.strip()
        hospital.address = clean_optional(form.address.data)
        hospital.phone = clean_optional(form.phone.data)
        hospital.email = clean_optional(form.email.data.lower() if form.email.data else None)
        hospital.is_active = form.is_active.data
        db.session.commit()
        flash(f"Hospital '{hospital.name}' updated.", "success")
        return redirect(url_for("staff_hospitals"))

    status_code = 400 if request.method == "POST" else 200
    return render_template(
        "hospital_form.html",
        form=form,
        hospital=hospital,
        is_edit=True,
    ), status_code


@app.route("/staff/doctors")
@role_required("staff", "admin")
def staff_doctors():
    """List all doctors with their hospital and specialty."""
    doctors = Doctor.query.order_by(Doctor.full_name.asc()).all()
    return render_template("doctors.html", doctors=doctors)


@app.route("/staff/doctors/new", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_create_doctor():
    """Add a new doctor."""
    form = DoctorForm()
    populate_doctor_form_choices(form)
    if form.validate_on_submit():
        doctor = Doctor(
            full_name=form.full_name.data.strip(),
            hospital_id=resolve_fk_id(Hospital, form.hospital_id.data),
            specialty_id=resolve_fk_id(Specialty, form.specialty_id.data),
            license_number=clean_optional(form.license_number.data),
            phone=clean_optional(form.phone.data),
            email=clean_optional(form.email.data.lower() if form.email.data else None),
            is_active=form.is_active.data,
        )
        db.session.add(doctor)
        db.session.commit()
        flash(f"Doctor '{doctor.full_name}' added.", "success")
        return redirect(url_for("staff_doctors"))

    status_code = 400 if request.method == "POST" else 200
    return render_template("doctor_form.html", form=form, is_edit=False), status_code


@app.route("/staff/doctors/<uuid:doctor_id>/edit", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_edit_doctor(doctor_id):
    """Edit an existing doctor."""
    doctor = db.get_or_404(Doctor, doctor_id)
    form = DoctorForm(obj=doctor, current_id=doctor.id)
    populate_doctor_form_choices(form)

    if request.method == "GET":
        form.hospital_id.data = str(doctor.hospital_id) if doctor.hospital_id else ""
        form.specialty_id.data = str(doctor.specialty_id) if doctor.specialty_id else ""

    if form.validate_on_submit():
        doctor.full_name = form.full_name.data.strip()
        doctor.hospital_id = resolve_fk_id(Hospital, form.hospital_id.data)
        doctor.specialty_id = resolve_fk_id(Specialty, form.specialty_id.data)
        doctor.license_number = clean_optional(form.license_number.data)
        doctor.phone = clean_optional(form.phone.data)
        doctor.email = clean_optional(form.email.data.lower() if form.email.data else None)
        doctor.is_active = form.is_active.data
        db.session.commit()
        flash(f"Doctor '{doctor.full_name}' updated.", "success")
        return redirect(url_for("staff_doctors"))

    status_code = 400 if request.method == "POST" else 200
    return render_template(
        "doctor_form.html",
        form=form,
        doctor=doctor,
        is_edit=True,
    ), status_code


def parse_decimal_amount(raw_value: str | None, label: str, default_zero: bool = False) -> tuple[Decimal | None, str | None]:
    """Parse a non-negative monetary amount rounded to 2 decimal places."""
    text = (raw_value or "").strip()
    if not text:
        if default_zero:
            return Decimal("0.00"), None
        return None, f"{label} is required."
    try:
        amount = Decimal(text).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None, f"{label} must be a valid number."
    if amount < 0:
        return None, f"{label} cannot be negative."
    return amount, None


def parse_quotation_submission(form_data) -> tuple[dict | None, list[str], list[dict]]:
    """Validate itemized quotation charges and compute server-side totals."""
    errors = []
    categories = form_data.getlist("item_category")
    descriptions = form_data.getlist("item_description")
    quantities = form_data.getlist("item_quantity")
    unit_prices = form_data.getlist("item_unit_price")

    row_count = max(len(categories), len(descriptions), len(quantities), len(unit_prices), 0)
    raw_rows = []
    parsed_items = []

    for idx in range(row_count):
        cat = (categories[idx] if idx < len(categories) else "treatment").strip().lower()
        desc = (descriptions[idx] if idx < len(descriptions) else "").strip()
        qty_raw = (quantities[idx] if idx < len(quantities) else "1").strip()
        price_raw = (unit_prices[idx] if idx < len(unit_prices) else "").strip()

        raw_rows.append(
            {
                "category": cat,
                "description": desc,
                "quantity": qty_raw or "1",
                "unit_price": price_raw,
            }
        )

        # Ignore completely blank rows where neither description nor price was entered
        if not desc and not price_raw:
            continue

        row_num = idx + 1
        if cat not in QUOTATION_CATEGORY_KEYS:
            errors.append(f"Row {row_num}: invalid charge category.")
        if len(desc) < 2 or len(desc) > 200:
            errors.append(f"Row {row_num}: description must be between 2 and 200 characters.")

        try:
            qty = int(qty_raw or "1")
        except ValueError:
            qty = 0
        if qty < 1 or qty > 1000:
            errors.append(f"Row {row_num}: quantity must be between 1 and 1000.")

        unit_price, price_err = parse_decimal_amount(price_raw, f"Row {row_num} unit price")
        if price_err:
            errors.append(price_err)

        if not errors and unit_price is not None and qty >= 1:
            line_total = (unit_price * qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            parsed_items.append(
                {
                    "category": cat,
                    "description": desc,
                    "quantity": qty,
                    "unit_price": unit_price,
                    "line_total": line_total,
                    "sort_order": len(parsed_items),
                }
            )

    if not parsed_items and not errors:
        errors.append("Please add at least one itemized charge.")

    currency = (form_data.get("currency") or "USD").strip().upper()
    if currency not in QUOTATION_CURRENCIES:
        errors.append("Invalid currency selected.")

    discount_amount, disc_err = parse_decimal_amount(
        form_data.get("discount_amount"), "Discount", default_zero=True
    )
    if disc_err:
        errors.append(disc_err)

    tax_amount, tax_err = parse_decimal_amount(
        form_data.get("tax_amount"), "Tax", default_zero=True
    )
    if tax_err:
        errors.append(tax_err)

    valid_until = None
    valid_until_raw = (form_data.get("valid_until") or "").strip()
    if valid_until_raw:
        try:
            valid_until = date.fromisoformat(valid_until_raw)
        except ValueError:
            errors.append("Valid Until must be a valid date (YYYY-MM-DD).")

    notes = clean_optional(form_data.get("notes"))

    if errors:
        return None, errors, raw_rows

    subtotal = sum((item["line_total"] for item in parsed_items), Decimal("0.00"))
    if discount_amount > subtotal + tax_amount:
        errors.append("Discount cannot exceed subtotal plus tax.")
        return None, errors, raw_rows

    total_amount = (subtotal - discount_amount + tax_amount).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return (
        {
            "currency": currency,
            "subtotal": subtotal,
            "discount_amount": discount_amount,
            "tax_amount": tax_amount,
            "total_amount": total_amount,
            "valid_until": valid_until,
            "notes": notes,
            "items": parsed_items,
        },
        [],
        raw_rows,
    )


def handle_quotation_create(case: PatientCase, source_quote: Quotation | None = None):
    """Create a new versioned quotation for a patient case."""
    if request.method == "POST":
        parsed, errors, raw_rows = parse_quotation_submission(request.form)
        if errors:
            return render_template(
                "quotation_form.html",
                case=case,
                categories=QUOTATION_CATEGORIES,
                currencies=QUOTATION_CURRENCIES,
                rows=raw_rows,
                form_values=request.form,
                errors=errors,
                source_quote=source_quote,
            ), 400

        max_version = (
            db.session.query(func.max(Quotation.version))
            .filter(Quotation.case_id == case.id)
            .scalar()
            or 0
        )
        next_version = max_version + 1

        # Supersede earlier pending versions so only the newest active quote awaits decision
        for existing in case.quotations:
            if existing.status == "pending":
                existing.status = "superseded"

        quote = Quotation(
            case_id=case.id,
            created_by_id=current_user.id,
            quote_number=f"QT-{case.case_number}-V{next_version}",
            version=next_version,
            currency=parsed["currency"],
            subtotal=parsed["subtotal"],
            discount_amount=parsed["discount_amount"],
            tax_amount=parsed["tax_amount"],
            total_amount=parsed["total_amount"],
            status="pending",
            notes=parsed["notes"],
            valid_until=parsed["valid_until"],
        )
        db.session.add(quote)
        db.session.flush()

        for item in parsed["items"]:
            db.session.add(QuotationItem(quotation_id=quote.id, **item))

        advance_milestone_if_earlier(case, "quotation")
        db.session.commit()
        flash(f"Quotation {quote.quote_number} (v{quote.version}) created.", "success")
        return redirect(url_for("view_quotation", quote_id=quote.id))

    if source_quote:
        default_rows = [
            {
                "category": item.category,
                "description": item.description,
                "quantity": str(item.quantity),
                "unit_price": f"{item.unit_price:.2f}",
            }
            for item in source_quote.items
        ]
        form_values = {
            "currency": source_quote.currency,
            "discount_amount": f"{source_quote.discount_amount:.2f}",
            "tax_amount": f"{source_quote.tax_amount:.2f}",
            "valid_until": source_quote.valid_until.isoformat() if source_quote.valid_until else "",
            "notes": source_quote.notes or "",
        }
    else:
        default_rows = [
            {"category": "treatment", "description": "", "quantity": "1", "unit_price": ""},
            {"category": "hospital", "description": "", "quantity": "1", "unit_price": ""},
            {"category": "travel", "description": "", "quantity": "1", "unit_price": ""},
            {"category": "accommodation", "description": "", "quantity": "1", "unit_price": ""},
            {"category": "service", "description": "", "quantity": "1", "unit_price": ""},
        ]
        form_values = {
            "currency": "USD",
            "discount_amount": "0.00",
            "tax_amount": "0.00",
            "valid_until": "",
            "notes": "",
        }

    return render_template(
        "quotation_form.html",
        case=case,
        categories=QUOTATION_CATEGORIES,
        currencies=QUOTATION_CURRENCIES,
        rows=default_rows,
        form_values=form_values,
        errors=[],
        source_quote=source_quote,
    )


@app.route("/staff/cases/<uuid:case_id>/quotations/new", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_create_quotation(case_id):
    """Create a new itemized quotation for an accessible patient case."""
    case = db.get_or_404(PatientCase, case_id)
    if not staff_can_access_case(current_user, case):
        abort(403)
    return handle_quotation_create(case)


@app.route("/staff/quotations/<uuid:quote_id>/revise", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_revise_quotation(quote_id):
    """Create a new quotation version prefilled from an existing version."""
    source_quote = db.get_or_404(Quotation, quote_id)
    case = source_quote.case
    if not staff_can_access_case(current_user, case):
        abort(403)
    return handle_quotation_create(case, source_quote=source_quote)


@app.route("/quotations/<uuid:quote_id>")
@login_required
def view_quotation(quote_id):
    """View a quotation version and its version history (authorized users only)."""
    quotation = db.get_or_404(Quotation, quote_id)
    if not user_can_access_case(current_user, quotation.case):
        abort(403)
    versions = (
        Quotation.query.filter_by(case_id=quotation.case_id)
        .order_by(Quotation.version.desc())
        .all()
    )
    return render_template(
        "quotation_detail.html",
        quotation=quotation,
        case=quotation.case,
        versions=versions,
        category_labels=dict(QUOTATION_CATEGORIES),
    )


@app.route("/patient/quotations/<uuid:quote_id>/respond", methods=["POST"])
@role_required("patient")
def patient_respond_quotation(quote_id):
    """Allow the owning patient to approve or reject a pending quotation."""
    quotation = db.get_or_404(Quotation, quote_id)
    profile = current_user.patient_profile
    if not profile or quotation.case.patient_id != profile.id:
        abort(403)

    if quotation.status != "pending":
        flash(f"Quotation v{quotation.version} is already {quotation.status}.", "warning")
        return redirect(url_for("view_quotation", quote_id=quotation.id))

    decision = (request.form.get("decision") or "").strip().lower()
    if decision not in ("approve", "reject"):
        flash("Invalid quotation response.", "danger")
        return redirect(url_for("view_quotation", quote_id=quotation.id))

    quotation.status = "approved" if decision == "approve" else "rejected"
    quotation.patient_decision_note = clean_optional(request.form.get("patient_decision_note"))
    quotation.responded_at = utc_now()
    if quotation.status == "approved":
        advance_milestone_if_earlier(quotation.case, "approval")
    db.session.commit()

    flash(f"Quotation {quotation.quote_number} has been {quotation.status}.", "success")
    return redirect(url_for("view_quotation", quote_id=quotation.id))


@app.route("/quotations/<uuid:quote_id>/pdf")
@login_required
def download_quotation_pdf(quote_id):
    """Generate and stream a downloadable PDF quotation to authorized users."""
    quotation = db.get_or_404(Quotation, quote_id)
    if not user_can_access_case(current_user, quotation.case):
        abort(403)

    pdf_buffer = generate_quotation_pdf(quotation)
    response = send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{quotation.quote_number}.pdf",
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def build_journey_rows(case: PatientCase) -> list[dict]:
    """Return ordered journey coordination rows for all 5 tracked services."""
    existing = {svc.service_type: svc for svc in case.journey_services}
    status_labels = dict(JOURNEY_STATUSES)
    rows = []
    for key, label in JOURNEY_SERVICES:
        svc = existing.get(key)
        status = svc.status if svc else "pending"
        rows.append(
            {
                "key": key,
                "label": label,
                "status": status,
                "status_label": status_labels.get(status, status.title()),
                "reference": svc.provider_or_reference if svc and svc.provider_or_reference else "",
                "scheduled_at": svc.scheduled_at if svc else None,
                "scheduled_input": (
                    svc.scheduled_at.strftime("%Y-%m-%dT%H:%M")
                    if svc and svc.scheduled_at
                    else ""
                ),
                "notes": svc.notes if svc and svc.notes else "",
                "updated_at": svc.updated_at if svc else None,
            }
        )
    return rows


def get_journey_progress(rows: list[dict]) -> tuple[int, int]:
    """Count completed/arranged services vs applicable services."""
    applicable = [r for r in rows if r["status"] != "not_required"]
    done = [r for r in applicable if r["status"] in ("arranged", "completed")]
    return len(done), len(applicable)


@app.route("/staff/cases/<uuid:case_id>/journey", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_case_journey(case_id):
    """Allow authorized staff or admin to update all 5 patient journey services."""
    case = db.get_or_404(PatientCase, case_id)
    if not staff_can_access_case(current_user, case):
        abort(403)

    if request.method == "POST":
        existing = {svc.service_type: svc for svc in case.journey_services}
        errors = []
        draft_rows = []
        old_stage = case.milestone_stage
        explicit_stage = (request.form.get("milestone_stage") or "").strip().lower()
        if explicit_stage and explicit_stage not in MILESTONE_KEYS:
            errors.append("Invalid journey milestone stage selected.")

        for key, label in JOURNEY_SERVICES:
            status_val = (request.form.get(f"{key}_status") or "pending").strip().lower()
            ref_val = (request.form.get(f"{key}_reference") or "").strip()
            sched_raw = (request.form.get(f"{key}_scheduled_at") or "").strip()
            notes_val = (request.form.get(f"{key}_notes") or "").strip()

            if status_val not in JOURNEY_STATUS_KEYS:
                errors.append(f"{label}: invalid status selected.")
            if len(ref_val) > 160:
                errors.append(f"{label}: provider/reference must be at most 160 characters.")
            if len(notes_val) > 1000:
                errors.append(f"{label}: notes must be at most 1000 characters.")

            scheduled_dt = None
            if sched_raw:
                try:
                    scheduled_dt = datetime.fromisoformat(sched_raw)
                    if scheduled_dt.tzinfo is None:
                        scheduled_dt = scheduled_dt.replace(tzinfo=timezone.utc)
                except ValueError:
                    errors.append(f"{label}: scheduled date/time must be valid.")

            draft_rows.append(
                {
                    "key": key,
                    "label": label,
                    "status": status_val,
                    "reference": ref_val,
                    "scheduled_dt": scheduled_dt,
                    "scheduled_input": sched_raw,
                    "notes": notes_val,
                }
            )

        if errors:
            timeline_steps, timeline_completed = build_timeline_steps(case)
            return render_template(
                "staff_journey.html",
                case=case,
                journey_rows=draft_rows,
                statuses=JOURNEY_STATUSES,
                milestones=JOURNEY_MILESTONES,
                selected_stage=explicit_stage or case.milestone_stage,
                timeline_steps=timeline_steps,
                timeline_completed=timeline_completed,
                errors=errors,
            ), 400

        statuses_by_key = {}
        for item in draft_rows:
            svc = existing.get(item["key"])
            if not svc:
                svc = PatientJourneyService(case_id=case.id, service_type=item["key"])
                db.session.add(svc)
            svc.status = item["status"]
            svc.provider_or_reference = item["reference"] or None
            svc.scheduled_at = item["scheduled_dt"]
            svc.notes = item["notes"] or None
            svc.updated_by_id = current_user.id
            statuses_by_key[item["key"]] = item["status"]

        if explicit_stage and explicit_stage != old_stage:
            case.milestone_stage = explicit_stage
        else:
            if any(
                statuses_by_key.get(k) in ("arranged", "completed")
                for k in ("flight", "visa_assistance")
            ):
                advance_milestone_if_earlier(case, "travel")
            if any(
                statuses_by_key.get(k) in ("arranged", "completed")
                for k in ("airport_pickup", "hotel")
            ):
                advance_milestone_if_earlier(case, "arrival")

        db.session.commit()
        flash(f"Journey coordination updated for {case.case_number}.", "success")
        return redirect(url_for("staff_case_journey", case_id=case.id))

    rows = build_journey_rows(case)
    timeline_steps, timeline_completed = build_timeline_steps(case)
    return render_template(
        "staff_journey.html",
        case=case,
        journey_rows=rows,
        statuses=JOURNEY_STATUSES,
        milestones=JOURNEY_MILESTONES,
        selected_stage=case.milestone_stage,
        timeline_steps=timeline_steps,
        timeline_completed=timeline_completed,
        errors=[],
    )


@app.route("/patient/cases/<uuid:case_id>/journey")
@role_required("patient")
def patient_case_journey(case_id):
    """Allow a patient to view journey details for their own case only."""
    case = db.get_or_404(PatientCase, case_id)
    profile = current_user.patient_profile
    if not profile or case.patient_id != profile.id:
        abort(403)

    rows = build_journey_rows(case)
    done_count, total_count = get_journey_progress(rows)
    timeline_steps, timeline_completed = build_timeline_steps(case)
    return render_template(
        "patient_journey.html",
        case=case,
        journey_rows=rows,
        done_count=done_count,
        total_count=total_count,
        timeline_steps=timeline_steps,
        timeline_completed=timeline_completed,
    )


@app.route("/staff/cases/<uuid:case_id>/payments", methods=["GET", "POST"])
@role_required("staff", "admin")
def staff_case_payments(case_id):
    """Allow authorized staff or admin to view and record case payments."""
    case = db.get_or_404(PatientCase, case_id)
    if not staff_can_access_case(current_user, case):
        abort(403)

    summary = get_case_payment_summary(case)
    form = PaymentRecordForm()

    if form.validate_on_submit():
        stored_filename = None
        clean_name = None
        mime_type = None

        uploaded_receipt = form.receipt_file.data
        if uploaded_receipt and uploaded_receipt.filename:
            try:
                clean_name, ext, mime_type, _ = validate_medical_document(
                    uploaded_receipt,
                    app.config["MAX_DOCUMENT_SIZE"],
                )
            except DocumentValidationError as exc:
                form.receipt_file.errors.append(str(exc))
                return render_template(
                    "staff_payments.html",
                    case=case,
                    form=form,
                    summary=summary,
                    method_labels=dict(PAYMENT_METHOD_CHOICES),
                ), 400
            stored_filename = save_private_document(
                uploaded_receipt,
                app.config["UPLOAD_FOLDER"],
                ext,
            )

        amount_dec = Decimal(form.amount.data).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        payment = PaymentRecord(
            case_id=case.id,
            quotation_id=summary["active_quote"].id if summary["active_quote"] else None,
            recorded_by_id=current_user.id,
            amount=amount_dec,
            currency=summary["currency"],
            payment_date=form.payment_date.data,
            payment_method=form.payment_method.data,
            receipt_number=clean_optional(form.receipt_number.data),
            receipt_original_filename=clean_name,
            receipt_stored_filename=stored_filename,
            receipt_mime_type=mime_type,
            notes=clean_optional(form.notes.data),
        )
        try:
            db.session.add(payment)
            db.session.commit()
        except Exception:
            db.session.rollback()
            if stored_filename:
                saved_path = resolve_private_document_path(
                    app.config["UPLOAD_FOLDER"], stored_filename
                )
                if os.path.exists(saved_path):
                    os.remove(saved_path)
            raise

        flash(f"Recorded payment of {summary['currency']} {amount_dec:.2f}.", "success")
        return redirect(url_for("staff_case_payments", case_id=case.id))

    status_code = 400 if request.method == "POST" else 200
    return render_template(
        "staff_payments.html",
        case=case,
        form=form,
        summary=summary,
        method_labels=dict(PAYMENT_METHOD_CHOICES),
    ), status_code


@app.route("/patient/cases/<uuid:case_id>/payments")
@role_required("patient")
def patient_case_payments(case_id):
    """Allow a patient to view payment balances and receipts for their own case."""
    case = db.get_or_404(PatientCase, case_id)
    profile = current_user.patient_profile
    if not profile or case.patient_id != profile.id:
        abort(403)

    summary = get_case_payment_summary(case)
    return render_template(
        "patient_payments.html",
        case=case,
        summary=summary,
        method_labels=dict(PAYMENT_METHOD_CHOICES),
    )


def serve_payment_receipt(payment_id, as_attachment: bool):
    """Authorize access and stream a private payment receipt file."""
    payment = db.get_or_404(PaymentRecord, payment_id)
    if not user_can_access_case(current_user, payment.case):
        abort(403)
    if not payment.receipt_stored_filename or not payment.receipt_mime_type:
        abort(404)
    return stream_private_file(
        payment.receipt_stored_filename,
        payment.receipt_original_filename or "receipt",
        payment.receipt_mime_type,
        as_attachment,
    )


@app.route("/payments/<uuid:payment_id>/receipt")
@login_required
def view_payment_receipt(payment_id):
    """View an authorized payment receipt inline."""
    return serve_payment_receipt(payment_id, as_attachment=False)


@app.route("/payments/<uuid:payment_id>/receipt/download")
@login_required
def download_payment_receipt(payment_id):
    """Download an authorized payment receipt as an attachment."""
    return serve_payment_receipt(payment_id, as_attachment=True)


@app.errorhandler(403)
def forbidden(_error):
    """Render a friendly Access Denied page when a role lacks permission."""
    return render_template("403.html"), 403


@app.errorhandler(404)
def not_found(_error):
    """Render a friendly Not Found page for invalid URLs or IDs."""
    return render_template("404.html"), 404


@app.errorhandler(413)
def request_too_large(_error):
    """Handle oversized upload requests with a friendly error message."""
    flash("Upload failed: file exceeds the maximum allowed size (5 MB).", "danger")
    return redirect(request.referrer or url_for("home"))
