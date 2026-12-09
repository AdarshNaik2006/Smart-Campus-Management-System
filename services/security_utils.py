import os
import uuid
from functools import wraps
from urllib.parse import urlparse

from flask import abort, current_app, flash, redirect, url_for
from flask_login import current_user
from werkzeug.utils import secure_filename


def role_required(*roles):
    """Restrict route access to users whose server-side role matches one of `roles`."""
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for("auth.login"))
            if not current_user.is_active:
                flash("Your account has been deactivated. Contact the Administrator.", "danger")
                return redirect(url_for("auth.logout"))
            if current_user.role_name not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapped
    return decorator


def admin_required(f):
    return role_required("admin")(f)


def faculty_required(f):
    return role_required("faculty")(f)


def student_required(f):
    return role_required("student")(f)


def allowed_file(filename: str, allowed_extensions: set[str]) -> bool:
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in allowed_extensions


def save_uploaded_file(file_storage, subfolder: str, allowed_extensions: set[str]):
    """Validate and save an uploaded file into static/uploads/<subfolder>.

    Returns (relative_path, original_filename, ext) or (None, None, None) if no file.
    Raises ValueError if the extension is not permitted.
    """
    if not file_storage or not file_storage.filename or file_storage.filename.strip() == "":
        return None, None, None

    raw_filename = file_storage.filename.strip()
    if not allowed_file(raw_filename, allowed_extensions):
        allowed_str = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"Unsupported file format. Allowed formats: {allowed_str}")

    ext = raw_filename.rsplit(".", 1)[1].lower()
    original_name = secure_filename(raw_filename)
    if not original_name or "." not in original_name:
        original_name = f"upload.{ext}"

    unique_name = f"{uuid.uuid4().hex}_{original_name}"
    target_dir = os.path.join(current_app.config["UPLOAD_FOLDER"], subfolder)
    os.makedirs(target_dir, exist_ok=True)
    abs_path = os.path.join(target_dir, unique_name)
    file_storage.save(abs_path)

    rel_path = f"{subfolder}/{unique_name}"
    return rel_path, original_name, ext


def resolve_safe_upload_path(rel_path: str, expected_subfolder: str = None) -> str:
    """Resolve a stored relative upload path safely within UPLOAD_FOLDER (and optional subfolder)."""
    if not rel_path:
        abort(404)
    upload_root = os.path.abspath(current_app.config["UPLOAD_FOLDER"])
    base_root = os.path.abspath(os.path.join(upload_root, expected_subfolder)) if expected_subfolder else upload_root
    candidate = os.path.abspath(os.path.join(upload_root, rel_path))
    if not candidate.startswith(base_root + os.sep) or not os.path.isfile(candidate):
        abort(404)
    return candidate


def is_safe_http_url(url: str) -> bool:
    if not url:
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
