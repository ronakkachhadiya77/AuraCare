import os
import uuid
from werkzeug.utils import secure_filename

ALLOWED_DOCUMENT_SIGNATURES = {
    "pdf": ("application/pdf", b"%PDF-"),
    "png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", b"\xff\xd8\xff"),
    "jpeg": ("image/jpeg", b"\xff\xd8\xff"),
}


class DocumentValidationError(ValueError):
    """Raised when an uploaded medical document fails security validation."""


def validate_medical_document(file_storage, max_size: int) -> tuple[str, str, str, int]:
    """Validate extension, size, and magic bytes for PDF, JPG, and PNG uploads."""
    if not file_storage or not file_storage.filename:
        raise DocumentValidationError("Please choose a file to upload.")

    clean_name = secure_filename(file_storage.filename)
    if not clean_name or "." not in clean_name:
        raise DocumentValidationError("Please upload a file with a valid .pdf, .jpg, or .png name.")

    ext = clean_name.rsplit(".", 1)[1].lower()
    if ext not in ALLOWED_DOCUMENT_SIGNATURES:
        raise DocumentValidationError("Only PDF, JPG, and PNG files are allowed.")

    mime_type, magic_prefix = ALLOWED_DOCUMENT_SIGNATURES[ext]
    stream = file_storage.stream
    stream.seek(0)
    payload = stream.read(max_size + 1)
    stream.seek(0)

    file_size = len(payload)
    if file_size == 0:
        raise DocumentValidationError("The uploaded file is empty.")
    if file_size > max_size:
        max_mb = max_size // (1024 * 1024)
        raise DocumentValidationError(f"File size exceeds the {max_mb} MB limit.")

    if not payload.startswith(magic_prefix):
        raise DocumentValidationError("File content does not match a valid PDF, JPG, or PNG file.")

    return clean_name, ext, mime_type, file_size


def save_private_document(file_storage, upload_folder: str, ext: str) -> str:
    """Save a validated document under a randomized filename outside static/."""
    os.makedirs(upload_folder, exist_ok=True)
    stored_filename = f"{uuid.uuid4().hex}.{ext}"
    destination = resolve_private_document_path(upload_folder, stored_filename)
    file_storage.stream.seek(0)
    file_storage.save(destination)
    return stored_filename


def resolve_private_document_path(upload_folder: str, stored_filename: str) -> str:
    """Resolve and verify a stored document path inside the private upload directory."""
    base_dir = os.path.abspath(upload_folder)
    target = os.path.abspath(os.path.join(base_dir, stored_filename))
    if os.path.commonpath([base_dir, target]) != base_dir:
        raise ValueError("Invalid document path.")
    return target
