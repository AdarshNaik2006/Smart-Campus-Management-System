import math
from datetime import datetime
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from database.db import db
from database.models import (
    AcademicYear,
    Assessment,
    AssessmentType,
    FacultySubjectAssignment,
    Semester,
    StudentMark,
    StudentProfile,
    Subject,
    User,
)
from services.marks_service import get_student_marks_summary, save_assessment_marks
from services.security_utils import admin_required, faculty_required, student_required
from services.vtu_grading_service import SPECIAL_STATUS_CODES, VTU_COMPONENTS, get_student_vtu_grade_card

marks_bp = Blueprint("marks", __name__, url_prefix="/marks")


@marks_bp.route("/admin", methods=["GET", "POST"])
@login_required
@admin_required
def admin_assessments():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add_type":
            name = request.form.get("name", "").strip()
            desc = request.form.get("description", "").strip()
            try:
                default_max = float(request.form.get("default_max_marks", 100.0))
            except ValueError:
                default_max = 100.0
            if not math.isfinite(default_max) or default_max <= 0:
                flash("Default maximum marks must be a positive finite number.", "danger")
                return redirect(url_for("marks.admin_assessments"))
            if not name:
                flash("Assessment type name is required.", "danger")
                return redirect(url_for("marks.admin_assessments"))
            if AssessmentType.query.filter_by(name=name).first():
                flash("Assessment type already exists.", "warning")
                return redirect(url_for("marks.admin_assessments"))
            db.session.add(AssessmentType(name=name, description=desc or None, default_max_marks=default_max))
            db.session.commit()
            flash(f"Assessment type '{name}' created.", "success")
            return redirect(url_for("marks.admin_assessments"))

        if action == "add_assessment":
            name = request.form.get("name", "").strip()
            type_id = request.form.get("assessment_type_id", type=int)
            subject_id = request.form.get("subject_id", type=int)
            semester_id = request.form.get("semester_id", type=int)
            ay_id = request.form.get("academic_year_id", type=int)
            date_str = request.form.get("assessment_date", "").strip()
            try:
                max_marks = float(request.form.get("max_marks", 0))
                passing_marks = float(request.form.get("passing_marks", 0))
            except ValueError:
                flash("Maximum and passing marks must be numbers.", "danger")
                return redirect(url_for("marks.admin_assessments"))

            if not (math.isfinite(max_marks) and math.isfinite(passing_marks)):
                flash("Maximum and passing marks must be finite numbers.", "danger")
                return redirect(url_for("marks.admin_assessments"))

            if not all([name, type_id, subject_id, semester_id]) or max_marks <= 0:
                flash("All assessment fields and positive max marks are required.", "danger")
                return redirect(url_for("marks.admin_assessments"))

            if passing_marks < 0 or passing_marks > max_marks:
                flash("Passing marks must be between 0 and max marks.", "danger")
                return redirect(url_for("marks.admin_assessments"))

            assess_date = None
            if date_str:
                try:
                    assess_date = datetime.strptime(date_str, "%Y-%m-%d").date()
                except ValueError:
                    pass

            vtu_component = request.form.get("vtu_component", "").strip() or None
            if vtu_component and vtu_component not in VTU_COMPONENTS:
                flash("Invalid VTU assessment component selected.", "danger")
                return redirect(url_for("marks.admin_assessments"))

            db.session.add(
                Assessment(
                    name=name,
                    assessment_type_id=type_id,
                    subject_id=subject_id,
                    semester_id=semester_id,
                    academic_year_id=ay_id,
                    max_marks=max_marks,
                    passing_marks=passing_marks,
                    vtu_component=vtu_component,
                    assessment_date=assess_date,
                    created_by=current_user.id,
                )
            )
            db.session.commit()
            flash(f"Assessment '{name}' configured.", "success")
            return redirect(url_for("marks.admin_assessments"))

    return render_template(
        "marks/admin.html",
        assessment_types=AssessmentType.query.order_by(AssessmentType.name).all(),
        assessments=Assessment.query.order_by(Assessment.created_at.desc()).all(),
        subjects=Subject.query.filter_by(is_active=True).order_by(Subject.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        academic_years=AcademicYear.query.order_by(AcademicYear.name.desc()).all(),
        vtu_components=VTU_COMPONENTS,
    )


@marks_bp.route("/admin/<int:assessment_id>/toggle-lock", methods=["POST"])
@login_required
@admin_required
def toggle_lock(assessment_id):
    assess = db.session.get(Assessment, assessment_id)
    if not assess:
        flash("Assessment not found.", "danger")
        return redirect(url_for("marks.admin_assessments"))
    assess.is_locked = not assess.is_locked
    db.session.commit()
    state = "locked" if assess.is_locked else "unlocked"
    flash(f"Assessment '{assess.name}' has been {state}.", "info")
    return redirect(url_for("marks.admin_assessments"))


@marks_bp.route("/admin/<int:assessment_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_assessment(assessment_id):
    assess = db.session.get(Assessment, assessment_id)
    if not assess:
        flash("Assessment not found.", "danger")
        return redirect(url_for("marks.admin_assessments"))
    if StudentMark.query.filter_by(assessment_id=assess.id).first():
        flash("Cannot delete assessment because student marks have already been recorded.", "warning")
        return redirect(url_for("marks.admin_assessments"))
    db.session.delete(assess)
    db.session.commit()
    flash("Assessment deleted.", "info")
    return redirect(url_for("marks.admin_assessments"))


@marks_bp.route("/faculty", methods=["GET", "POST"])
@login_required
@faculty_required
def faculty_marks():
    fp = current_user.faculty_profile
    assigned = FacultySubjectAssignment.query.filter_by(faculty_id=fp.id, is_active=True).all()
    assigned_subject_ids = {a.subject_id for a in assigned}

    assessments = (
        Assessment.query.filter(Assessment.subject_id.in_(assigned_subject_ids))
        .order_by(Assessment.created_at.desc())
        .all()
        if assigned_subject_ids
        else []
    )

    selected_id = request.values.get("assessment_id", type=int) or (assessments[0].id if assessments else None)
    selected_assessment = db.session.get(Assessment, selected_id) if selected_id else None

    if selected_assessment and selected_assessment.subject_id not in assigned_subject_ids:
        flash("You are not authorized to enter marks for that subject.", "danger")
        return redirect(url_for("marks.faculty_marks"))

    students = []
    existing_marks = {}
    if selected_assessment:
        # Students belonging to any section assigned to this faculty for this subject
        matching_assigns = [a for a in assigned if a.subject_id == selected_assessment.subject_id]
        section_ids = [a.section_id for a in matching_assigns]
        students = (
            StudentProfile.query.join(User)
            .filter(
                User.is_active.is_(True),
                StudentProfile.department_id == selected_assessment.subject.department_id,
                StudentProfile.semester_id == selected_assessment.semester_id,
                StudentProfile.section_id.in_(section_ids),
            )
            .order_by(StudentProfile.roll_number)
            .all()
        )
        for m in StudentMark.query.filter_by(assessment_id=selected_assessment.id).all():
            existing_marks[m.student_id] = m

    if request.method == "POST" and selected_assessment:
        marks_payload = {}
        try:
            for s in students:
                raw_val = request.form.get(f"marks_{s.id}", "").strip()
                raw_status = request.form.get(f"status_{s.id}", "").strip().upper() or None
                if raw_val == "" and not raw_status:
                    continue
                score = float(raw_val) if raw_val != "" else 0.0
                remarks = request.form.get(f"remarks_{s.id}", "").strip() or None
                marks_payload[s.id] = (score, remarks, raw_status)

            count = save_assessment_marks(selected_assessment.id, marks_payload, current_user.id)
            flash(f"Saved marks for {count} student(s).", "success")
            return redirect(url_for("marks.faculty_marks", assessment_id=selected_assessment.id))
        except ValueError as exc:
            flash(str(exc), "danger")

    return render_template(
        "marks/faculty.html",
        assessments=assessments,
        selected_assessment=selected_assessment,
        students=students,
        existing_marks=existing_marks,
        special_statuses=sorted(SPECIAL_STATUS_CODES),
    )


@marks_bp.route("/student")
@login_required
@student_required
def student_marks():
    sp = current_user.student_profile
    summary = get_student_marks_summary(sp.id)
    vtu_grade_card = get_student_vtu_grade_card(sp.id)
    chart_labels = [row["subject"].code for row in summary["subjects"]]
    chart_percentages = [row["percentage"] for row in summary["subjects"]]
    return render_template(
        "marks/student.html",
        profile=sp,
        summary=summary,
        vtu_grade_card=vtu_grade_card,
        chart_labels=chart_labels,
        chart_percentages=chart_percentages,
    )
