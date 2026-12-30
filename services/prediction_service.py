"""Service layer for experimental Student SEE Performance Prediction.

Integrates ``ml_experiments.predictor.AcademicPerformancePredictor`` without
modifying official ``StudentMark`` records, VTU grading calculations, or
database schemas.
"""

import logging
import math
import os
import threading
from typing import Optional

from flask import current_app, has_app_context

from database.db import db
from database.models import (
    AcademicYear,
    FacultyProfile,
    FacultySubjectAssignment,
    StudentEnrollment,
    StudentProfile,
    Subject,
    User,
)
from ml_experiments.predictor import REQUIRED_FEATURES, AcademicPerformancePredictor
from services.attendance_service import get_student_subject_attendance
from services.vtu_grading_service import get_student_vtu_grade_card


logger = logging.getLogger(__name__)


EXPERIMENTAL_DISCLAIMER = (
    "Experimental ML Prediction: This estimated SEE score (out of 50) is generated "
    "by an offline Experiment C model trained on a 3,000-record synthetic dataset. "
    "It has NOT been validated on real college examination records, does NOT modify "
    "official marks or VTU SGPA, and does NOT guarantee SEE eligibility."
)


class ModelArtifactUnavailableError(RuntimeError):
    """Raised when the trained .joblib model artifact is missing on disk."""


class ModelLoadError(RuntimeError):
    """Raised when loading or running the serialized model artifact fails."""


_PREDICTOR_LOCK = threading.RLock()
_PREDICTOR_CACHE: dict[str, tuple[Optional[float], AcademicPerformancePredictor]] = {}

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MODEL_RELATIVE_PATH = os.path.join(
    "ml_experiments", "outputs", "train_val_test", "best_model_overall.joblib"
)
DEFAULT_MODEL_PATH = os.path.normpath(os.path.join(PROJECT_ROOT, DEFAULT_MODEL_RELATIVE_PATH))


def _anchor_to_project_root(path_value: str) -> str:
    """Resolve relative model paths against the project root rather than os.getcwd()."""
    if os.path.isabs(path_value):
        return os.path.normpath(path_value)
    root = (
        current_app.root_path
        if has_app_context() and getattr(current_app, "root_path", None)
        else PROJECT_ROOT
    )
    return os.path.normpath(os.path.join(root, path_value))


def resolve_model_path(model_path: Optional[str] = None) -> str:
    """Resolve the trained model artifact path anchored to the project root."""
    if model_path:
        return _anchor_to_project_root(model_path)
    if has_app_context():
        configured = current_app.config.get("PREDICTION_MODEL_PATH")
        if configured:
            return _anchor_to_project_root(configured)
    env_configured = os.getenv("PREDICTION_MODEL_PATH", "").strip()
    if env_configured:
        return _anchor_to_project_root(env_configured)
    return DEFAULT_MODEL_PATH


def _get_artifact_mtime(path: str) -> Optional[float]:
    """Return file modification timestamp if the artifact exists, else None."""
    try:
        return os.path.getmtime(path) if os.path.isfile(path) else None
    except OSError:
        return None


def clear_predictor_cache() -> None:
    """Clear cached AcademicPerformancePredictor instances (primarily for tests)."""
    with _PREDICTOR_LOCK:
        _PREDICTOR_CACHE.clear()


def get_predictor(model_path: Optional[str] = None) -> AcademicPerformancePredictor:
    """Return a thread-safe cached AcademicPerformancePredictor, refreshing on artifact mtime changes."""
    resolved = resolve_model_path(model_path)
    with _PREDICTOR_LOCK:
        current_mtime = _get_artifact_mtime(resolved)
        cached = _PREDICTOR_CACHE.get(resolved)
        if cached is not None:
            cached_mtime, predictor = cached
            if cached_mtime == current_mtime:
                return predictor
        predictor = AcademicPerformancePredictor(model_path=resolved)
        _PREDICTOR_CACHE[resolved] = (current_mtime, predictor)
        return predictor


def is_model_artifact_available(model_path: Optional[str] = None) -> bool:
    """Check whether the pre-trained model artifact exists on disk."""
    return os.path.isfile(resolve_model_path(model_path))


def _resolve_active_academic_year_id(student: Optional[StudentProfile] = None) -> Optional[int]:
    """Resolve the active academic year per project conventions (current AY, else student's AY)."""
    current_ay = AcademicYear.query.filter_by(is_current=True).first()
    if current_ay:
        return current_ay.id
    if student and student.academic_year_id:
        return student.academic_year_id
    return None


def get_student_allowed_subjects(student: StudentProfile) -> list[Subject]:
    """Return active subjects accessible via current department/semester or active-year enrollment."""
    if not student:
        return []

    dept_sem_subjects = (
        Subject.query.filter_by(
            department_id=student.department_id,
            semester_id=student.semester_id,
            is_active=True,
        )
        .order_by(Subject.code.asc())
        .all()
    )

    enroll_query = StudentEnrollment.query.filter_by(student_id=student.id, status="enrolled")
    active_ay_id = _resolve_active_academic_year_id(student)
    if active_ay_id is not None:
        enroll_query = enroll_query.filter_by(academic_year_id=active_ay_id)
    enrolled_rows = enroll_query.order_by(StudentEnrollment.id.asc()).all()

    subj_map = {s.id: s for s in dept_sem_subjects}
    for enr in enrolled_rows:
        if enr.subject and enr.subject.is_active and enr.subject.id not in subj_map:
            subj_map[enr.subject.id] = enr.subject

    return sorted(subj_map.values(), key=lambda s: s.code)


def get_faculty_assignments(faculty: FacultyProfile) -> list[FacultySubjectAssignment]:
    """Return active subject/class assignments belonging to a faculty profile."""
    if not faculty:
        return []
    assignments = (
        FacultySubjectAssignment.query.filter_by(faculty_id=faculty.id, is_active=True)
        .all()
    )
    active_assignments = [a for a in assignments if a.subject and a.subject.is_active]
    active_assignments.sort(
        key=lambda a: (
            a.subject.code if a.subject else "",
            a.semester.number if a.semester else 0,
            a.section.name if a.section else "",
        )
    )
    return active_assignments


def get_students_for_assignment(assignment: FacultySubjectAssignment) -> list[StudentProfile]:
    """Return active students belonging to an authorized faculty class assignment."""
    if not assignment:
        return []
    return (
        StudentProfile.query.join(User, StudentProfile.user_id == User.id)
        .filter(
            User.is_active.is_(True),
            StudentProfile.department_id == assignment.department_id,
            StudentProfile.semester_id == assignment.semester_id,
            StudentProfile.section_id == assignment.section_id,
        )
        .order_by(StudentProfile.roll_number.asc())
        .all()
    )


def extract_student_subject_features(student: StudentProfile, subject: Subject) -> dict:
    """Gather reliable DB feature values and identify inputs needing manual entry."""
    credits_val = int(subject.credits) if subject.credits is not None else None
    credits_supported = credits_val is not None and 1 <= credits_val <= 4
    see_required = bool(subject.see_required)
    is_non_credit = (subject.evaluation_scheme or "regular_theory") == "non_credit"
    prediction_supported = credits_supported and see_required and not is_non_credit

    unsupported_reasons = []
    if is_non_credit:
        unsupported_reasons.append(
            "SEE prediction is not applicable for Non-Credit Mandatory / Audit courses."
        )
    elif not see_required:
        unsupported_reasons.append(
            "SEE prediction is not applicable because this subject is configured as CIE-Only (no SEE exam)."
        )
    if not credits_supported:
        unsupported_reasons.append(
            "Subject Credits must be between 1 and 4 for the trained SEE prediction model."
        )

    if credits_supported:
        credits_note = f"Loaded from subject record ({credits_val} credit(s))."
    elif credits_val is not None:
        credits_note = (
            f"Subject carries {credits_val} credit(s), but the trained model only "
            "supports subjects with 1 to 4 credits."
        )
    else:
        credits_note = "Subject credits are not configured."

    att_stats = get_student_subject_attendance(student.id, subject.id)
    if att_stats["conducted"] > 0:
        att_val = round(float(att_stats["percentage"]), 2)
        att_available = True
        att_note = (
            f"Loaded from attendance records "
            f"({att_stats['present']} / {att_stats['conducted']} conducted classes)."
        )
    else:
        att_val = None
        att_available = False
        att_note = (
            "No conducted attendance sessions recorded yet for this subject; "
            "enter Attendance Percentage manually (0–100)."
        )

    cie_val = None
    cie_available = False
    vtu_status_note = None
    grade_card_failed = False
    try:
        grade_card = get_student_vtu_grade_card(student.id, semester_id=subject.semester_id)
        for sem_card in grade_card.get("semesters", []):
            for course in sem_card.get("courses", []):
                if course.get("subject_id") == subject.id:
                    if course.get("total_cie") is not None:
                        cie_val = round(float(course["total_cie"]), 2)
                        cie_available = True
                    if course.get("letter_grade") == "DX":
                        vtu_status_note = (
                            "Note: Official VTU status based on recorded data is currently DX "
                            "(ineligible for SEE). This experimental prediction does not grant eligibility."
                        )
                    break
    except Exception:
        logger.exception(
            "Failed to read VTU grade card CIE for student_id=%s, subject_id=%s",
            student.id,
            subject.id,
        )
        cie_val = None
        cie_available = False
        grade_card_failed = True

    if cie_available:
        cie_note = f"Loaded from VTU CIE components ({cie_val:.2f} / 50)."
    elif grade_card_failed:
        cie_note = (
            "Could not extract VTU CIE automatically due to incomplete or invalid grade-card records; "
            "enter expected Total CIE Marks manually (0–50)."
        )
    else:
        cie_note = (
            "Complete VTU CIE components are not yet recorded for this subject; "
            "enter expected Total CIE Marks manually (0–50)."
        )

    fields = {
        "Previous_CGPA": {
            "label": "Previous CGPA",
            "value": None,
            "source": "manual",
            "available_in_db": False,
            "min": 0,
            "max": 10,
            "step": "0.01",
            "placeholder": "e.g. 7.85",
            "note": "Previous cumulative CGPA is not stored in the database; enter manually (0.00–10.00).",
        },
        "Backlog_Count": {
            "label": "Backlog Count",
            "value": None,
            "source": "manual",
            "available_in_db": False,
            "min": 0,
            "step": "1",
            "placeholder": "e.g. 0",
            "note": "Historical backlog count is not stored in the database; enter manually (whole number >= 0).",
        },
        "Attendance_Percentage": {
            "label": "Attendance Percentage (%)",
            "value": att_val,
            "source": "database" if att_available else "manual",
            "available_in_db": att_available,
            "min": 0,
            "max": 100,
            "step": "0.01",
            "placeholder": "e.g. 85.0",
            "note": att_note,
        },
        "Total_CIE_Marks": {
            "label": "Total CIE Marks (/ 50)",
            "value": cie_val,
            "source": "database" if cie_available else "manual",
            "available_in_db": cie_available,
            "min": 0,
            "max": 50,
            "step": "0.01",
            "placeholder": "e.g. 38.0",
            "note": cie_note,
        },
        "Subject_Credits": {
            "label": "Subject Credits",
            "value": credits_val,
            "source": "database",
            "available_in_db": True,
            "supported": credits_supported,
            "min": 1,
            "max": 4,
            "step": "1",
            "placeholder": "1–4",
            "note": credits_note,
        },
    }

    return {
        "fields": fields,
        "credits_supported": credits_supported,
        "see_required": see_required,
        "is_non_credit": is_non_credit,
        "prediction_supported": prediction_supported,
        "unsupported_reasons": unsupported_reasons,
        "vtu_status_note": vtu_status_note,
        "attendance_conducted": att_stats["conducted"],
    }


def _parse_finite_number(raw_value: str, label: str) -> float:
    text = (raw_value or "").strip()
    if not text:
        raise ValueError(f"{label} is required.")
    try:
        num = float(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a valid number.") from exc
    if not math.isfinite(num):
        raise ValueError(f"{label} must be a finite number (NaN and Infinity are not allowed).")
    return num


def parse_and_build_features(extracted: dict, form_data) -> tuple[dict, dict, list[str]]:
    """Combine authoritative DB values with validated manual inputs.

    Returns ``(features_dict, submitted_display_values, errors)``.
    """
    fields = extracted["fields"]
    features = {}
    submitted = {}
    errors = []

    for key in REQUIRED_FEATURES:
        meta = fields[key]
        if meta["available_in_db"]:
            submitted[key] = "" if meta["value"] is None else str(meta["value"])
        else:
            submitted[key] = (form_data.get(key) or "").strip()

    if not extracted.get("prediction_supported", True):
        for reason in extracted.get("unsupported_reasons", []):
            if reason not in errors:
                errors.append(reason)
        if not errors:
            errors.append("SEE prediction is not applicable for the selected subject.")

    for key in REQUIRED_FEATURES:
        meta = fields[key]
        label = meta["label"]
        if meta["available_in_db"]:
            raw_val = meta["value"]
            if raw_val is None:
                errors.append(f"{label} is missing in the database.")
                continue
            try:
                num = float(raw_val)
            except (TypeError, ValueError):
                errors.append(f"{label} in the database is not numeric.")
                continue
            if not math.isfinite(num):
                errors.append(f"{label} must be a finite number.")
                continue
        else:
            try:
                num = _parse_finite_number(submitted[key], label)
            except ValueError as exc:
                errors.append(str(exc))
                continue

        if key == "Previous_CGPA" and not (0.0 <= num <= 10.0):
            errors.append("Previous CGPA must be between 0 and 10.")
        elif key == "Backlog_Count" and (num < 0 or not num.is_integer()):
            errors.append("Backlog Count must be a non-negative whole number.")
        elif key == "Attendance_Percentage" and not (0.0 <= num <= 100.0):
            errors.append("Attendance Percentage must be between 0 and 100.")
        elif key == "Total_CIE_Marks" and not (0.0 <= num <= 50.0):
            errors.append("Total CIE Marks must be between 0 and 50.")
        elif key == "Subject_Credits" and not (1.0 <= num <= 4.0) and extracted.get("credits_supported", True):
            errors.append("Subject Credits must be between 1 and 4 for the trained model.")

        features[key] = int(num) if key == "Backlog_Count" and num.is_integer() and num >= 0 else num

    return features, submitted, errors


def predict_see_marks(features: dict, model_path: Optional[str] = None) -> float:
    """Validate inputs separately and run SEE prediction (/ 50) using cached predictor."""
    predictor = get_predictor(model_path=model_path)
    # Validate inputs before model loading/inference so internal ML errors are never
    # confused with input validation errors.
    predictor._validate_features(features)

    try:
        with _PREDICTOR_LOCK:
            return float(predictor.predict_single(features))
    except FileNotFoundError as exc:
        logger.warning("Trained SEE prediction model artifact is missing.")
        raise ModelArtifactUnavailableError(
            "The trained ML model artifact (ml_experiments/outputs/train_val_test/"
            "best_model_overall.joblib) is not present in this workspace. "
            "Prediction cannot run until the verified artifact is supplied."
        ) from exc
    except Exception as exc:
        logger.exception("Failed to load or run the trained ML model artifact.")
        raise ModelLoadError(
            "The prediction model could not be loaded or executed cleanly. Please contact the Administrator."
        ) from exc
