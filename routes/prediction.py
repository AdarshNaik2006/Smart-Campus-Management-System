from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from services.prediction_service import (
    EXPERIMENTAL_DISCLAIMER,
    ModelArtifactUnavailableError,
    ModelLoadError,
    extract_student_subject_features,
    get_faculty_assignments,
    get_student_allowed_subjects,
    get_students_for_assignment,
    is_model_artifact_available,
    parse_and_build_features,
    predict_see_marks,
)
from services.security_utils import faculty_required, student_required

prediction_bp = Blueprint("prediction", __name__, url_prefix="/prediction")


def _default_submitted_values(extracted: dict | None) -> dict:
    if not extracted:
        return {}
    return {
        key: ("" if meta["value"] is None else str(meta["value"]))
        for key, meta in extracted["fields"].items()
    }


@prediction_bp.route("/student", methods=["GET", "POST"])
@login_required
@student_required
def student_prediction():
    profile = current_user.student_profile
    if not profile:
        flash("Student profile is not configured. Contact Administrator.", "danger")
        return redirect(url_for("auth.logout"))

    subjects = get_student_allowed_subjects(profile)
    raw_subject_id = request.values.get("subject_id", "").strip()
    selected_subject = None

    if raw_subject_id:
        try:
            subj_id_int = int(raw_subject_id)
        except ValueError:
            abort(403)
        selected_subject = next((s for s in subjects if s.id == subj_id_int), None)
        if selected_subject is None:
            abort(403)
    elif request.method == "GET" and subjects:
        selected_subject = subjects[0]

    extracted = extract_student_subject_features(profile, selected_subject) if selected_subject else None
    submitted_values = _default_submitted_values(extracted)
    prediction_result = None
    validation_errors = []
    artifact_available = is_model_artifact_available()

    if request.method == "POST":
        if not selected_subject or not extracted:
            flash("Please select an eligible subject to run SEE prediction.", "warning")
        else:
            features, submitted_values, validation_errors = parse_and_build_features(extracted, request.form)
            if validation_errors:
                for err in validation_errors:
                    flash(err, "danger")
            else:
                try:
                    predicted_see = predict_see_marks(features)
                    prediction_result = {
                        "predicted_see": predicted_see,
                        "features": features,
                        "projected_total": round(features["Total_CIE_Marks"] + predicted_see, 2),
                    }
                except (ModelArtifactUnavailableError, ModelLoadError, ValueError, TypeError) as exc:
                    flash(str(exc), "danger")

    return render_template(
        "prediction/index.html",
        role_mode="student",
        student_profile=profile,
        subjects=subjects,
        selected_subject=selected_subject,
        extracted=extracted,
        submitted_values=submitted_values,
        prediction_result=prediction_result,
        validation_errors=validation_errors,
        artifact_available=artifact_available,
        disclaimer=EXPERIMENTAL_DISCLAIMER,
    )


@prediction_bp.route("/faculty", methods=["GET", "POST"])
@login_required
@faculty_required
def faculty_prediction():
    fp = current_user.faculty_profile
    if not fp:
        flash("Faculty profile is not configured. Contact Administrator.", "danger")
        return redirect(url_for("auth.logout"))

    assignments = get_faculty_assignments(fp)
    raw_assign_id = request.values.get("assignment_id", "").strip()
    selected_assign = None

    if raw_assign_id:
        try:
            assign_id_int = int(raw_assign_id)
        except ValueError:
            abort(403)
        selected_assign = next((a for a in assignments if a.id == assign_id_int), None)
        if selected_assign is None:
            abort(403)
    elif request.method == "GET" and assignments:
        selected_assign = assignments[0]

    students = get_students_for_assignment(selected_assign) if selected_assign else []
    raw_student_id = request.values.get("student_id", "").strip()
    selected_student = None

    if raw_student_id:
        if not selected_assign:
            abort(403)
        try:
            stud_id_int = int(raw_student_id)
        except ValueError:
            abort(403)
        selected_student = next((s for s in students if s.id == stud_id_int), None)
        if selected_student is None:
            abort(403)
    elif request.method == "GET" and students:
        selected_student = students[0]

    # Reject subject_id tampering on faculty form if supplied
    raw_subject_override = request.form.get("subject_id", "").strip()
    if request.method == "POST" and raw_subject_override:
        if not selected_assign or raw_subject_override != str(selected_assign.subject_id):
            abort(403)

    selected_subject = selected_assign.subject if selected_assign else None
    extracted = (
        extract_student_subject_features(selected_student, selected_subject)
        if selected_student and selected_subject
        else None
    )
    submitted_values = _default_submitted_values(extracted)
    prediction_result = None
    validation_errors = []
    artifact_available = is_model_artifact_available()

    if request.method == "POST":
        if not selected_assign or not selected_student or not extracted:
            flash("Please select an assigned class and enrolled student to predict SEE marks.", "warning")
        else:
            features, submitted_values, validation_errors = parse_and_build_features(extracted, request.form)
            if validation_errors:
                for err in validation_errors:
                    flash(err, "danger")
            else:
                try:
                    predicted_see = predict_see_marks(features)
                    prediction_result = {
                        "predicted_see": predicted_see,
                        "features": features,
                        "projected_total": round(features["Total_CIE_Marks"] + predicted_see, 2),
                    }
                except (ModelArtifactUnavailableError, ModelLoadError, ValueError, TypeError) as exc:
                    flash(str(exc), "danger")

    return render_template(
        "prediction/index.html",
        role_mode="faculty",
        faculty_profile=fp,
        assignments=assignments,
        selected_assign=selected_assign,
        students=students,
        selected_student=selected_student,
        selected_subject=selected_subject,
        extracted=extracted,
        submitted_values=submitted_values,
        prediction_result=prediction_result,
        validation_errors=validation_errors,
        artifact_available=artifact_available,
        disclaimer=EXPERIMENTAL_DISCLAIMER,
    )
