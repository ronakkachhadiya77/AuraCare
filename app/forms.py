from datetime import date
import re
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField, FileRequired
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    EqualTo,
    InputRequired,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)
from app.models import Doctor, Hospital, PatientCase, Specialty, User

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_REGEX = re.compile(r"^[+\d\s().-]+$")


def validate_email_format(form, field):
    """Ensure the entered email looks like a valid address."""
    email = (field.data or "").strip().lower()
    if not EMAIL_REGEX.fullmatch(email):
        raise ValidationError("Please enter a valid email address.")


def validate_phone_number(form, field):
    """Validate optional phone numbers (7-15 digits with standard formatting)."""
    raw = (field.data or "").strip()
    if not raw:
        return
    if not PHONE_REGEX.fullmatch(raw):
        raise ValidationError("Phone number can only contain digits, spaces, +, -, and parentheses.")
    digits = [ch for ch in raw if ch.isdigit()]
    if not (7 <= len(digits) <= 15):
        raise ValidationError("Phone number must contain between 7 and 15 digits.")


class RegisterForm(FlaskForm):
    """Registration form with validation for new AuraCare users."""

    full_name = StringField(
        "Full Name",
        validators=[
            DataRequired(message="Please enter your full name."),
            Length(min=2, max=120, message="Full name must be between 2 and 120 characters."),
        ],
    )
    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Please enter your email address."),
            Length(max=255, message="Email address is too long."),
            validate_email_format,
        ],
    )
    role = SelectField(
        "Account Type",
        choices=[("patient", "Patient"), ("staff", "Healthcare Staff")],
        default="patient",
        validators=[DataRequired(message="Please choose an account type.")],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(message="Please create a password."),
            Length(min=8, max=128, message="Password must be at least 8 characters long."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords do not match."),
        ],
    )
    submit = SubmitField("Create Account")

    def validate_email(self, field):
        """Prevent duplicate registrations with the same email."""
        normalized_email = (field.data or "").strip().lower()
        existing_user = User.query.filter_by(email=normalized_email).first()
        if existing_user:
            raise ValidationError("An account with this email already exists. Please log in instead.")

    def validate_password(self, field):
        """Require at least one letter and one number for stronger passwords."""
        password = field.data or ""
        if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
            raise ValidationError("Password must include at least one letter and one number.")


class LoginForm(FlaskForm):
    """Login form for existing AuraCare users."""

    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Please enter your email address."),
            validate_email_format,
        ],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(message="Please enter your password.")],
    )
    remember_me = BooleanField("Keep me signed in")
    submit = SubmitField("Sign In")


class PatientProfileForm(FlaskForm):
    """Validated form for patients to view and update their profile and contacts."""

    full_name = StringField(
        "Full Name",
        validators=[
            DataRequired(message="Please enter your full name."),
            Length(min=2, max=120, message="Full name must be between 2 and 120 characters."),
        ],
    )
    date_of_birth = DateField(
        "Date of Birth",
        format="%Y-%m-%d",
        validators=[Optional()],
    )
    gender = SelectField(
        "Gender",
        choices=[
            ("", "Prefer not to say"),
            ("female", "Female"),
            ("male", "Male"),
            ("non_binary", "Non-binary"),
            ("other", "Other"),
        ],
        default="",
        validators=[Optional()],
    )
    phone = StringField(
        "Phone Number",
        validators=[
            Optional(),
            Length(max=30, message="Phone number must be at most 30 characters."),
            validate_phone_number,
        ],
    )
    blood_group = SelectField(
        "Blood Group",
        choices=[
            ("", "Select blood group"),
            ("A+", "A+"),
            ("A-", "A-"),
            ("B+", "B+"),
            ("B-", "B-"),
            ("AB+", "AB+"),
            ("AB-", "AB-"),
            ("O+", "O+"),
            ("O-", "O-"),
        ],
        default="",
        validators=[Optional()],
    )
    emergency_contact_name = StringField(
        "Emergency Contact Name",
        validators=[
            Optional(),
            Length(min=2, max=120, message="Contact name must be between 2 and 120 characters."),
        ],
    )
    emergency_contact_phone = StringField(
        "Emergency Contact Phone",
        validators=[
            Optional(),
            Length(max=30, message="Contact phone must be at most 30 characters."),
            validate_phone_number,
        ],
    )
    submit = SubmitField("Save Profile")

    def validate_date_of_birth(self, field):
        """Ensure date of birth is realistic and not in the future."""
        dob = field.data
        if not dob:
            return
        if dob > date.today():
            raise ValidationError("Date of birth cannot be in the future.")
        if dob < date(1900, 1, 1):
            raise ValidationError("Please enter a valid date of birth after 1900.")


CASE_STATUS_CHOICES = [
    ("open", "Open"),
    ("in_progress", "In Progress"),
    ("resolved", "Resolved"),
    ("closed", "Closed"),
]

CASE_PRIORITY_CHOICES = [
    ("low", "Low"),
    ("medium", "Medium"),
    ("high", "High"),
    ("urgent", "Urgent"),
]


class BaseCaseForm(FlaskForm):
    """Shared validated fields for creating and updating patient cases."""

    title = StringField(
        "Case Title",
        validators=[
            DataRequired(message="Please enter a case title."),
            Length(min=3, max=200, message="Title must be between 3 and 200 characters."),
        ],
    )
    description = TextAreaField(
        "Clinical Summary / Description",
        validators=[
            Optional(),
            Length(max=2000, message="Description must be at most 2000 characters."),
        ],
    )
    coordinator_id = SelectField(
        "Assigned Coordinator",
        choices=[("", "Unassigned")],
        default="",
        validators=[Optional()],
    )
    hospital_id = SelectField(
        "Hospital",
        choices=[("", "Not assigned")],
        default="",
        validators=[Optional()],
    )
    doctor_id = SelectField(
        "Assigned Doctor",
        choices=[("", "Not assigned")],
        default="",
        validators=[Optional()],
    )
    status = SelectField(
        "Case Status",
        choices=CASE_STATUS_CHOICES,
        default="open",
        validators=[DataRequired(message="Please choose a case status.")],
    )
    priority = SelectField(
        "Priority",
        choices=CASE_PRIORITY_CHOICES,
        default="medium",
        validators=[DataRequired(message="Please choose a priority level.")],
    )
    notes = TextAreaField(
        "Coordinator Notes",
        validators=[
            Optional(),
            Length(max=2000, message="Notes must be at most 2000 characters."),
        ],
    )


class PatientCaseCreateForm(BaseCaseForm):
    """Form for staff/admins to create and assign a new patient case."""

    patient_id = SelectField(
        "Patient",
        choices=[],
        validators=[DataRequired(message="Please select a patient.")],
    )
    case_number = StringField(
        "Case Reference Number (leave blank to auto-generate)",
        validators=[
            Optional(),
            Length(min=3, max=40, message="Reference number must be 3 to 40 characters."),
        ],
    )
    submit = SubmitField("Create Case")

    def validate_case_number(self, field):
        """Ensure custom case reference numbers are unique."""
        ref = (field.data or "").strip().upper()
        if ref and PatientCase.query.filter_by(case_number=ref).first():
            raise ValidationError("That case reference number already exists.")


class PatientCaseUpdateForm(BaseCaseForm):
    """Form for staff/admins to update status, notes, and coordinator assignment."""

    submit = SubmitField("Save Case Updates")


class CaseDocumentUploadForm(FlaskForm):
    """Form for uploading PDF, JPG, or PNG medical documents to a case."""

    title = StringField(
        "Document Label (optional)",
        validators=[
            Optional(),
            Length(max=150, message="Document label must be at most 150 characters."),
        ],
    )
    document = FileField(
        "Medical Document (PDF, JPG, PNG — max 5 MB)",
        validators=[
            FileRequired(message="Please select a file to upload."),
            FileAllowed(
                ["pdf", "jpg", "jpeg", "png"],
                message="Only PDF, JPG, and PNG files are allowed.",
            ),
        ],
    )
    submit = SubmitField("Upload Document")


class SpecialtyForm(FlaskForm):
    """Form for creating or editing a medical specialty."""

    name = StringField(
        "Specialty Name",
        validators=[
            DataRequired(message="Please enter a specialty name."),
            Length(min=2, max=120, message="Specialty name must be between 2 and 120 characters."),
        ],
    )
    description = TextAreaField(
        "Description",
        validators=[
            Optional(),
            Length(max=1000, message="Description must be at most 1000 characters."),
        ],
    )
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save Specialty")

    def __init__(self, *args, current_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_id = current_id

    def validate_name(self, field):
        """Ensure specialty names remain unique (case-insensitive)."""
        name = (field.data or "").strip()
        existing = Specialty.query.filter(Specialty.name.ilike(name)).first()
        if existing and existing.id != self.current_id:
            raise ValidationError("A specialty with this name already exists.")


class HospitalForm(FlaskForm):
    """Form for creating or editing a partner hospital."""

    name = StringField(
        "Hospital Name",
        validators=[
            DataRequired(message="Please enter the hospital name."),
            Length(min=2, max=160, message="Hospital name must be between 2 and 160 characters."),
        ],
    )
    city = StringField(
        "City",
        validators=[
            DataRequired(message="Please enter the city."),
            Length(min=2, max=100, message="City must be between 2 and 100 characters."),
        ],
    )
    address = StringField(
        "Street Address",
        validators=[
            Optional(),
            Length(max=255, message="Address must be at most 255 characters."),
        ],
    )
    phone = StringField(
        "Phone Number",
        validators=[
            Optional(),
            Length(max=30, message="Phone number must be at most 30 characters."),
            validate_phone_number,
        ],
    )
    email = StringField(
        "Contact Email",
        validators=[
            Optional(),
            Length(max=255, message="Email address is too long."),
            validate_email_format,
        ],
    )
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save Hospital")

    def __init__(self, *args, current_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_id = current_id

    def validate_name(self, field):
        """Ensure hospital names remain unique (case-insensitive)."""
        name = (field.data or "").strip()
        existing = Hospital.query.filter(Hospital.name.ilike(name)).first()
        if existing and existing.id != self.current_id:
            raise ValidationError("A hospital with this name already exists.")


class DoctorForm(FlaskForm):
    """Form for creating or editing a doctor in the AuraCare directory."""

    full_name = StringField(
        "Doctor Full Name",
        validators=[
            DataRequired(message="Please enter the doctor's full name."),
            Length(min=2, max=120, message="Name must be between 2 and 120 characters."),
        ],
    )
    hospital_id = SelectField(
        "Hospital",
        choices=[("", "Unassigned")],
        default="",
        validators=[Optional()],
    )
    specialty_id = SelectField(
        "Specialty",
        choices=[("", "Unassigned")],
        default="",
        validators=[Optional()],
    )
    license_number = StringField(
        "Medical License Number",
        validators=[
            Optional(),
            Length(max=80, message="License number must be at most 80 characters."),
        ],
    )
    phone = StringField(
        "Phone Number",
        validators=[
            Optional(),
            Length(max=30, message="Phone number must be at most 30 characters."),
            validate_phone_number,
        ],
    )
    email = StringField(
        "Email Address",
        validators=[
            Optional(),
            Length(max=255, message="Email address is too long."),
            validate_email_format,
        ],
    )
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save Doctor")

    def __init__(self, *args, current_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_id = current_id

    def validate_license_number(self, field):
        """Ensure non-empty license numbers remain unique."""
        lic = (field.data or "").strip()
        if not lic:
            return
        existing = Doctor.query.filter(Doctor.license_number.ilike(lic)).first()
        if existing and existing.id != self.current_id:
            raise ValidationError("That license number is already registered to another doctor.")


PAYMENT_METHOD_CHOICES = [
    ("bank_transfer", "Bank Transfer"),
    ("card", "Card (POS / Offline)"),
    ("cash", "Cash"),
    ("wire", "Wire Transfer"),
    ("cheque", "Cheque"),
    ("other", "Other"),
]


class PaymentRecordForm(FlaskForm):
    """Form for staff/admins to record manual payments and receipts."""

    amount = DecimalField(
        "Amount Paid",
        places=2,
        validators=[
            InputRequired(message="Please enter the payment amount."),
            NumberRange(min=0.01, message="Payment amount must be greater than 0."),
        ],
    )
    payment_date = DateField(
        "Payment Date",
        format="%Y-%m-%d",
        default=date.today,
        validators=[DataRequired(message="Please enter the payment date.")],
    )
    payment_method = SelectField(
        "Payment Method",
        choices=PAYMENT_METHOD_CHOICES,
        default="bank_transfer",
        validators=[DataRequired(message="Please select a payment method.")],
    )
    receipt_number = StringField(
        "Receipt / Transaction Reference",
        validators=[
            Optional(),
            Length(max=80, message="Receipt reference must be at most 80 characters."),
        ],
    )
    receipt_file = FileField(
        "Receipt File (optional: PDF, JPG, PNG — max 5 MB)",
        validators=[
            Optional(),
            FileAllowed(
                ["pdf", "jpg", "jpeg", "png"],
                message="Only PDF, JPG, and PNG receipts are allowed.",
            ),
        ],
    )
    notes = TextAreaField(
        "Payment Notes",
        validators=[
            Optional(),
            Length(max=1000, message="Notes must be at most 1000 characters."),
        ],
    )
    submit = SubmitField("Record Payment")

    def validate_payment_date(self, field):
        """Ensure payment dates are not in the future."""
        if not field.data:
            return
        if field.data > date.today():
            raise ValidationError("Payment date cannot be in the future.")
        if field.data < date(2000, 1, 1):
            raise ValidationError("Please enter a valid payment date after 2000.")
