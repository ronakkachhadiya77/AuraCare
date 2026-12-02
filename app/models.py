from datetime import datetime, timezone
import uuid
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash
from app.extensions import db


def utc_now():
    """Return the current UTC timestamp."""
    return datetime.now(timezone.utc)


class TimestampMixin:
    """Reusable created_at and updated_at UTC timestamps."""

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=db.func.now(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=db.func.now(),
    )


class User(UserMixin, TimestampMixin, db.Model):
    """Application account for patients, clinical staff, and administrators."""

    __tablename__ = "users"
    __table_args__ = (
        db.CheckConstraint(
            "role IN ('patient', 'staff', 'admin')",
            name="ck_users_role",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(
        db.String(20),
        nullable=False,
        default="patient",
        server_default="patient",
    )
    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default=db.true(),
    )

    patient_profile = db.relationship(
        "PatientProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    staff_profile = db.relationship(
        "StaffProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def set_password(self, password: str) -> None:
        """Hash and store the user's password securely."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        """Verify a plaintext password against the stored hash."""
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        """Return True when the user has the admin role."""
        return self.role == "admin"

    @property
    def is_staff(self) -> bool:
        """Return True when the user has the staff role."""
        return self.role == "staff"

    @property
    def is_patient(self) -> bool:
        """Return True when the user has the patient role."""
        return self.role == "patient"

    def has_role(self, *roles: str) -> bool:
        """Check whether the user's role matches any of the given roles."""
        return self.role in roles

    @property
    def display_name(self) -> str:
        """Return the user's profile name if available, otherwise their email."""
        if self.patient_profile:
            return self.patient_profile.full_name
        if self.staff_profile:
            return self.staff_profile.full_name
        return self.email

    def __repr__(self):
        return f"<User {self.email} ({self.role})>"


class PatientProfile(TimestampMixin, db.Model):
    """Patient demographic and emergency contact profile."""

    __tablename__ = "patient_profiles"

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        db.Uuid,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    full_name = db.Column(db.String(120), nullable=False)
    date_of_birth = db.Column(db.Date, nullable=True)
    gender = db.Column(db.String(30), nullable=True)
    phone = db.Column(db.String(30), nullable=True)
    blood_group = db.Column(db.String(10), nullable=True)
    emergency_contact_name = db.Column(db.String(120), nullable=True)
    emergency_contact_phone = db.Column(db.String(30), nullable=True)

    user = db.relationship("User", back_populates="patient_profile")
    cases = db.relationship(
        "PatientCase",
        back_populates="patient",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<PatientProfile {self.full_name}>"


class StaffProfile(TimestampMixin, db.Model):
    """Clinical or care-team staff profile."""

    __tablename__ = "staff_profiles"
    __table_args__ = (
        db.CheckConstraint(
            "staff_type IN ('doctor', 'nurse', 'coordinator', 'therapist', 'other')",
            name="ck_staff_profiles_staff_type",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        db.Uuid,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    full_name = db.Column(db.String(120), nullable=False)
    staff_type = db.Column(
        db.String(30),
        nullable=False,
        default="doctor",
        server_default="doctor",
    )
    specialization = db.Column(db.String(120), nullable=True)
    license_number = db.Column(db.String(80), nullable=True, unique=True)
    phone = db.Column(db.String(30), nullable=True)
    is_available = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default=db.true(),
    )

    user = db.relationship("User", back_populates="staff_profile")
    case_assignments = db.relationship(
        "CaseAssignment",
        back_populates="staff",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<StaffProfile {self.full_name} ({self.staff_type})>"


class Specialty(TimestampMixin, db.Model):
    """Medical specialty for AuraCare doctors."""

    __tablename__ = "specialties"

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    name = db.Column(db.String(120), nullable=False, unique=True, index=True)
    description = db.Column(db.Text, nullable=True)
    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default=db.true(),
    )

    doctors = db.relationship("Doctor", back_populates="specialty")

    def __repr__(self):
        return f"<Specialty {self.name}>"


class Hospital(TimestampMixin, db.Model):
    """Partner hospital or clinic facility within AuraCare."""

    __tablename__ = "hospitals"

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    name = db.Column(db.String(160), nullable=False, unique=True, index=True)
    city = db.Column(db.String(100), nullable=False)
    address = db.Column(db.String(255), nullable=True)
    phone = db.Column(db.String(30), nullable=True)
    email = db.Column(db.String(255), nullable=True)
    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default=db.true(),
    )

    doctors = db.relationship("Doctor", back_populates="hospital")
    cases = db.relationship("PatientCase", back_populates="hospital")

    def __repr__(self):
        return f"<Hospital {self.name} ({self.city})>"


class Doctor(TimestampMixin, db.Model):
    """Doctor directory record linked to a hospital and specialty."""

    __tablename__ = "doctors"

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    full_name = db.Column(db.String(120), nullable=False, index=True)
    hospital_id = db.Column(
        db.Uuid,
        db.ForeignKey("hospitals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    specialty_id = db.Column(
        db.Uuid,
        db.ForeignKey("specialties.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    license_number = db.Column(db.String(80), nullable=True, unique=True)
    phone = db.Column(db.String(30), nullable=True)
    email = db.Column(db.String(255), nullable=True)
    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default=db.true(),
    )

    hospital = db.relationship("Hospital", back_populates="doctors")
    specialty = db.relationship("Specialty", back_populates="doctors")
    cases = db.relationship("PatientCase", back_populates="doctor")

    def __repr__(self):
        return f"<Doctor {self.full_name}>"


class PatientCase(TimestampMixin, db.Model):
    """Patient care case tracked within AuraCare."""

    __tablename__ = "patient_cases"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('open', 'in_progress', 'resolved', 'closed')",
            name="ck_patient_cases_status",
        ),
        db.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name="ck_patient_cases_priority",
        ),
        db.CheckConstraint(
            "milestone_stage IN ('enquiry', 'medical_review', 'quotation', 'approval', "
            "'travel', 'arrival', 'treatment', 'discharge', 'follow_up')",
            name="ck_patient_cases_milestone_stage",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    case_number = db.Column(db.String(40), nullable=False, unique=True, index=True)
    patient_id = db.Column(
        db.Uuid,
        db.ForeignKey("patient_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_id = db.Column(
        db.Uuid,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    hospital_id = db.Column(
        db.Uuid,
        db.ForeignKey("hospitals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    doctor_id = db.Column(
        db.Uuid,
        db.ForeignKey("doctors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    status = db.Column(
        db.String(30),
        nullable=False,
        default="open",
        server_default="open",
    )
    priority = db.Column(
        db.String(20),
        nullable=False,
        default="medium",
        server_default="medium",
    )
    milestone_stage = db.Column(
        db.String(30),
        nullable=False,
        default="enquiry",
        server_default="enquiry",
    )
    closed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    patient = db.relationship("PatientProfile", back_populates="cases")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    hospital = db.relationship("Hospital", back_populates="cases")
    doctor = db.relationship("Doctor", back_populates="cases")
    assignments = db.relationship(
        "CaseAssignment",
        back_populates="case",
        cascade="all, delete-orphan",
    )
    documents = db.relationship(
        "CaseDocument",
        back_populates="case",
        cascade="all, delete-orphan",
        order_by="CaseDocument.created_at.desc()",
    )
    quotations = db.relationship(
        "Quotation",
        back_populates="case",
        cascade="all, delete-orphan",
        order_by="Quotation.version.desc()",
    )
    journey_services = db.relationship(
        "PatientJourneyService",
        back_populates="case",
        cascade="all, delete-orphan",
    )
    payments = db.relationship(
        "PaymentRecord",
        back_populates="case",
        cascade="all, delete-orphan",
        order_by="PaymentRecord.payment_date.desc(), PaymentRecord.created_at.desc()",
    )

    @property
    def active_assignment(self):
        """Return the active primary assignment for this case, if any."""
        active = [a for a in self.assignments if a.status == "active"]
        for assignment in active:
            if assignment.assignment_role == "primary":
                return assignment
        return active[0] if active else None

    @property
    def assigned_coordinator(self):
        """Return the currently assigned coordinator StaffProfile, if any."""
        assignment = self.active_assignment
        return assignment.staff if assignment else None

    def __repr__(self):
        return f"<PatientCase {self.case_number} ({self.status})>"


class CaseAssignment(TimestampMixin, db.Model):
    """Assignment linking a staff member to a patient case."""

    __tablename__ = "case_assignments"
    __table_args__ = (
        db.UniqueConstraint(
            "case_id",
            "staff_id",
            name="uq_case_assignments_case_staff",
        ),
        db.CheckConstraint(
            "assignment_role IN ('primary', 'secondary', 'consultant')",
            name="ck_case_assignments_role",
        ),
        db.CheckConstraint(
            "status IN ('active', 'completed', 'reassigned')",
            name="ck_case_assignments_status",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    case_id = db.Column(
        db.Uuid,
        db.ForeignKey("patient_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    staff_id = db.Column(
        db.Uuid,
        db.ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assignment_role = db.Column(
        db.String(40),
        nullable=False,
        default="primary",
        server_default="primary",
    )
    status = db.Column(
        db.String(20),
        nullable=False,
        default="active",
        server_default="active",
    )
    notes = db.Column(db.Text, nullable=True)
    assigned_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=db.func.now(),
    )

    case = db.relationship("PatientCase", back_populates="assignments")
    staff = db.relationship("StaffProfile", back_populates="case_assignments")

    def __repr__(self):
        return f"<CaseAssignment case={self.case_id} staff={self.staff_id}>"


class CaseDocument(TimestampMixin, db.Model):
    """Private medical document attached to a patient case."""

    __tablename__ = "case_documents"
    __table_args__ = (
        db.CheckConstraint(
            "mime_type IN ('application/pdf', 'image/jpeg', 'image/png')",
            name="ck_case_documents_mime_type",
        ),
        db.CheckConstraint(
            "file_size > 0 AND file_size <= 5242880",
            name="ck_case_documents_file_size",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    case_id = db.Column(
        db.Uuid,
        db.ForeignKey("patient_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by_id = db.Column(
        db.Uuid,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(150), nullable=True)
    original_filename = db.Column(db.String(255), nullable=False)
    stored_filename = db.Column(db.String(255), nullable=False, unique=True)
    mime_type = db.Column(db.String(100), nullable=False)
    file_size = db.Column(db.Integer, nullable=False)

    case = db.relationship("PatientCase", back_populates="documents")
    uploaded_by = db.relationship("User", foreign_keys=[uploaded_by_id])

    @property
    def size_display(self) -> str:
        """Return a human-readable file size string."""
        if self.file_size < 1024:
            return f"{self.file_size} B"
        if self.file_size < 1024 * 1024:
            return f"{self.file_size / 1024:.1f} KB"
        return f"{self.file_size / (1024 * 1024):.2f} MB"

    def __repr__(self):
        return f"<CaseDocument {self.original_filename} ({self.mime_type})>"


class Quotation(TimestampMixin, db.Model):
    """Versioned itemized cost quotation for a patient care case."""

    __tablename__ = "quotations"
    __table_args__ = (
        db.UniqueConstraint(
            "case_id",
            "version",
            name="uq_quotations_case_version",
        ),
        db.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'superseded')",
            name="ck_quotations_status",
        ),
        db.CheckConstraint("version >= 1", name="ck_quotations_version"),
        db.CheckConstraint(
            "subtotal >= 0 AND discount_amount >= 0 AND tax_amount >= 0 AND total_amount >= 0",
            name="ck_quotations_amounts",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    case_id = db.Column(
        db.Uuid,
        db.ForeignKey("patient_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_id = db.Column(
        db.Uuid,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    quote_number = db.Column(db.String(40), nullable=False, unique=True, index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    currency = db.Column(db.String(10), nullable=False, default="USD", server_default="USD")
    subtotal = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    discount_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0, server_default="0")
    tax_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0, server_default="0")
    total_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    notes = db.Column(db.Text, nullable=True)
    valid_until = db.Column(db.Date, nullable=True)
    patient_decision_note = db.Column(db.Text, nullable=True)
    responded_at = db.Column(db.DateTime(timezone=True), nullable=True)

    case = db.relationship("PatientCase", back_populates="quotations")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    items = db.relationship(
        "QuotationItem",
        back_populates="quotation",
        cascade="all, delete-orphan",
        order_by="QuotationItem.sort_order.asc()",
    )

    def __repr__(self):
        return f"<Quotation {self.quote_number} v{self.version} ({self.status})>"


class QuotationItem(db.Model):
    """Single itemized charge belonging to a quotation version."""

    __tablename__ = "quotation_items"
    __table_args__ = (
        db.CheckConstraint(
            "category IN ('treatment', 'hospital', 'travel', 'accommodation', 'service')",
            name="ck_quotation_items_category",
        ),
        db.CheckConstraint(
            "quantity >= 1 AND unit_price >= 0 AND line_total >= 0",
            name="ck_quotation_items_values",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    quotation_id = db.Column(
        db.Uuid,
        db.ForeignKey("quotations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category = db.Column(db.String(30), nullable=False)
    description = db.Column(db.String(200), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    line_total = db.Column(db.Numeric(12, 2), nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    quotation = db.relationship("Quotation", back_populates="items")

    def __repr__(self):
        return f"<QuotationItem {self.category}: {self.description}>"


class PatientJourneyService(TimestampMixin, db.Model):
    """Travel and local logistics service tracked for a patient care case."""

    __tablename__ = "patient_journey_services"
    __table_args__ = (
        db.UniqueConstraint(
            "case_id",
            "service_type",
            name="uq_journey_case_service_type",
        ),
        db.CheckConstraint(
            "service_type IN ('flight', 'visa_assistance', 'hotel', 'airport_pickup', 'local_transport')",
            name="ck_journey_service_type",
        ),
        db.CheckConstraint(
            "status IN ('not_required', 'pending', 'in_progress', 'arranged', 'completed')",
            name="ck_journey_status",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    case_id = db.Column(
        db.Uuid,
        db.ForeignKey("patient_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    updated_by_id = db.Column(
        db.Uuid,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    service_type = db.Column(db.String(30), nullable=False)
    status = db.Column(
        db.String(30),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    provider_or_reference = db.Column(db.String(160), nullable=True)
    scheduled_at = db.Column(db.DateTime(timezone=True), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    case = db.relationship("PatientCase", back_populates="journey_services")
    updated_by = db.relationship("User", foreign_keys=[updated_by_id])

    def __repr__(self):
        return f"<PatientJourneyService {self.service_type}: {self.status}>"


class PaymentRecord(TimestampMixin, db.Model):
    """Manual payment record and receipt tracked against a patient case."""

    __tablename__ = "payment_records"
    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_payment_records_amount"),
        db.CheckConstraint(
            "payment_method IN ('bank_transfer', 'card', 'cash', 'wire', 'cheque', 'other')",
            name="ck_payment_records_method",
        ),
        db.CheckConstraint(
            "receipt_mime_type IS NULL OR "
            "receipt_mime_type IN ('application/pdf', 'image/jpeg', 'image/png')",
            name="ck_payment_records_receipt_mime",
        ),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    case_id = db.Column(
        db.Uuid,
        db.ForeignKey("patient_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quotation_id = db.Column(
        db.Uuid,
        db.ForeignKey("quotations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    recorded_by_id = db.Column(
        db.Uuid,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(10), nullable=False, default="USD", server_default="USD")
    payment_date = db.Column(db.Date, nullable=False)
    payment_method = db.Column(db.String(40), nullable=False)
    receipt_number = db.Column(db.String(80), nullable=True)
    receipt_original_filename = db.Column(db.String(255), nullable=True)
    receipt_stored_filename = db.Column(db.String(255), nullable=True, unique=True)
    receipt_mime_type = db.Column(db.String(100), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    case = db.relationship("PatientCase", back_populates="payments")
    quotation = db.relationship("Quotation")
    recorded_by = db.relationship("User", foreign_keys=[recorded_by_id])

    def __repr__(self):
        return f"<PaymentRecord {self.currency} {self.amount} ({self.payment_method})>"
