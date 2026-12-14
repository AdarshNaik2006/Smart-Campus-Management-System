import math
from datetime import datetime, timezone
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required

from database.db import db
from database.models import (
    Assignment,
    AssignmentSubmission,
    FacultySubjectAssignment,
    Section,
    StudentProfile,
    Subject,
    User,
)
from services.notification_service import create_bulk_notifications, create_notification
from services.security_utils import faculty_required, resolve_safe_upload_path, save_uploaded_file, student_required

assignments_bp = Blueprint("assignments", __name__, url_prefix="/assignments")


@assignments_bp.route("/faculty", methods=["GET", "POST"])
@login_required
@faculty_required
def faculty_assignments():
    fp = current_user.faculty_profile
    assigned = FacultySubjectAssignment.query.filter_by(faculty_id=fp.id, is_active=True).all()
    assigned_subject_ids = {a.subject_id for a in assigned}

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        subject_id = request.form.get("subject_id", type=int)
        section_id = request.form.get("section_id", type=int)
        due_str = request.form.get("due_date", "").strip()
        allow_late = bool(request.form.get("allow_late"))
        raw_max = request.form.get("max_marks", "").strip()
        if raw_max == "":
            max_marks = 10.0
        else:
            try:
                max_marks = float(raw_max)
            except ValueError:
                flash("Max marks must be a valid finite positive number.", "danger")
                return redirect(url_for("assignments.faculty_assignments"))

        if (
            not all([title, description, subject_id, due_str])
            or subject_id not in assigned_subject_ids
            or not math.isfinite(max_marks)
            or max_marks <= 0
        ):
            flash("Please fill all required assignment fields with finite positive max marks for your assigned subject.", "danger")
            return redirect(url_for("assignments.faculty_assignments"))

        try:
            due_dt = datetime.strptime(due_str, "%Y-%m-%dT%H:%M")
        except ValueError:
            try:
                due_dt = datetime.strptime(due_str, "%Y-%m-%d")
            except ValueError:
                flash("Invalid due date format.", "danger")
                return redirect(url_for("assignments.faculty_assignments"))

        subject = db.session.get(Subject, subject_id)
        attachment_path = None
        file_obj = request.files.get("attachment")
        if file_obj and file_obj.filename:
            try:
                attachment_path, _, _ = save_uploaded_file(
                    file_obj, "assignments", current_app.config["ALLOWED_ASSIGNMENT_EXTENSIONS"]
                )
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("assignments.faculty_assignments"))

        assignment = Assignment(
            title=title,
            description=description,
            subject_id=subject.id,
            department_id=subject.department_id,
            semester_id=subject.semester_id,
            section_id=section_id or None,
            faculty_id=fp.id,
            max_marks=max_marks,
            due_date=due_dt,
            allow_late=allow_late,
            attachment_path=attachment_path,
        )
        db.session.add(assignment)
        db.session.flush()

        # Notify target students
        stud_q = StudentProfile.query.join(User).filter(
            User.is_active.is_(True),
            StudentProfile.department_id == subject.department_id,
            StudentProfile.semester_id == subject.semester_id,
        )
        if section_id:
            stud_q = stud_q.filter(StudentProfile.section_id == section_id)
        target_user_ids = [s.user_id for s in stud_q.all()]
        create_bulk_notifications(
            target_user_ids,
            title=f"New Assignment: {title}",
            message=f"{subject.code} - {subject.name} | Due: {due_dt.strftime('%d %b %Y %H:%M')}",
            category="assignment",
            link_url="/assignments/student",
        )
        db.session.commit()
        flash("Assignment created and students notified.", "success")
        return redirect(url_for("assignments.faculty_assignments"))

    assignments_list = Assignment.query.filter_by(faculty_id=fp.id).order_by(Assignment.created_at.desc()).all()
    subjects = [db.session.get(Subject, sid) for sid in sorted(assigned_subject_ids)]
    sections = Section.query.filter_by(is_active=True).order_by(Section.name).all()
    return render_template(
        "assignments/faculty.html",
        assignments=assignments_list,
        subjects=[s for s in subjects if s],
        sections=sections,
    )


@assignments_bp.route("/faculty/<int:assignment_id>/toggle-late", methods=["POST"])
@login_required
@faculty_required
def toggle_allow_late(assignment_id):
    fp = current_user.faculty_profile
    assignment = db.session.get(Assignment, assignment_id)
    if not assignment or assignment.faculty_id != fp.id:
        abort(403)
    assignment.allow_late = not assignment.allow_late
    db.session.commit()
    state = "enabled" if assignment.allow_late else "disabled"
    flash(f"Late submissions {state} for '{assignment.title}'.", "info")
    return redirect(url_for("assignments.faculty_assignments"))


@assignments_bp.route("/faculty/<int:assignment_id>/delete", methods=["POST"])
@login_required
@faculty_required
def delete_assignment(assignment_id):
    fp = current_user.faculty_profile
    assignment = db.session.get(Assignment, assignment_id)
    if not assignment or assignment.faculty_id != fp.id:
        abort(403)
    db.session.delete(assignment)
    db.session.commit()
    flash("Assignment deleted.", "info")
    return redirect(url_for("assignments.faculty_assignments"))


@assignments_bp.route("/faculty/<int:assignment_id>/submissions", methods=["GET", "POST"])
@login_required
@faculty_required
def review_submissions(assignment_id):
    fp = current_user.faculty_profile
    assignment = db.session.get(Assignment, assignment_id)
    if not assignment or assignment.faculty_id != fp.id:
        abort(403)

    if request.method == "POST":
        sub_id = request.form.get("submission_id", type=int)
        submission = db.session.get(AssignmentSubmission, sub_id)
        if not submission or submission.assignment_id != assignment.id:
            flash("Submission not found.", "danger")
            return redirect(url_for("assignments.review_submissions", assignment_id=assignment.id))

        try:
            marks = float(request.form.get("marks_awarded", ""))
        except ValueError:
            flash("Marks must be a valid number.", "danger")
            return redirect(url_for("assignments.review_submissions", assignment_id=assignment.id))

        if not math.isfinite(marks):
            flash("Marks must be a finite number.", "danger")
            return redirect(url_for("assignments.review_submissions", assignment_id=assignment.id))

        if marks < 0 or marks > assignment.max_marks:
            flash(f"Marks must be between 0 and {assignment.max_marks}.", "danger")
            return redirect(url_for("assignments.review_submissions", assignment_id=assignment.id))

        feedback = request.form.get("feedback", "").strip()
        submission.marks_awarded = marks
        submission.feedback = feedback or None
        submission.status = "evaluated"
        submission.evaluated_by = current_user.id
        submission.evaluated_at = datetime.now(timezone.utc).replace(tzinfo=None)

        create_notification(
            user_id=submission.student.user_id,
            title=f"Assignment Evaluated: {assignment.title}",
            message=f"You scored {marks}/{assignment.max_marks}. Check faculty feedback.",
            category="assignment",
            link_url="/assignments/student",
        )
        db.session.commit()
        flash("Submission evaluated successfully.", "success")
        return redirect(url_for("assignments.review_submissions", assignment_id=assignment.id))

    submissions = (
        AssignmentSubmission.query.filter_by(assignment_id=assignment.id)
        .order_by(AssignmentSubmission.submitted_at.asc())
        .all()
    )
    return render_template(
        "assignments/submissions.html",
        assignment=assignment,
        submissions=submissions,
    )


@assignments_bp.route("/student", methods=["GET", "POST"])
@login_required
@student_required
def student_assignments():
    sp = current_user.student_profile
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    if request.method == "POST":
        assignment_id = request.form.get("assignment_id", type=int)
        assignment = db.session.get(Assignment, assignment_id)
        if not assignment:
            flash("Assignment not found.", "danger")
            return redirect(url_for("assignments.student_assignments"))

        # Verify student belongs to assignment target
        if (
            assignment.department_id != sp.department_id
            or assignment.semester_id != sp.semester_id
            or (assignment.section_id and assignment.section_id != sp.section_id)
        ):
            abort(403)

        is_late = now > assignment.due_date
        if is_late and not assignment.allow_late:
            flash("Submission deadline has passed. Late submissions are not accepted for this assignment.", "danger")
            return redirect(url_for("assignments.student_assignments"))

        existing = AssignmentSubmission.query.filter_by(
            assignment_id=assignment.id, student_id=sp.id
        ).first()
        if existing and existing.status == "evaluated":
            flash("This assignment has already been evaluated and cannot be resubmitted.", "warning")
            return redirect(url_for("assignments.student_assignments"))

        text_answer = request.form.get("submission_text", "").strip()
        file_obj = request.files.get("submission_file")

        file_path = None
        original_filename = None
        if file_obj and file_obj.filename:
            try:
                file_path, original_filename, _ = save_uploaded_file(
                    file_obj, "submissions", current_app.config["ALLOWED_ASSIGNMENT_EXTENSIONS"]
                )
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("assignments.student_assignments"))

        if not text_answer and not file_path:
            flash("Please provide either a text response or upload a valid PDF/DOC/DOCX file.", "danger")
            return redirect(url_for("assignments.student_assignments"))

        if existing:
            existing.submission_text = text_answer or existing.submission_text
            if file_path:
                existing.file_path = file_path
                existing.original_filename = original_filename
            existing.submitted_at = now
            existing.is_late = is_late
        else:
            db.session.add(
                AssignmentSubmission(
                    assignment_id=assignment.id,
                    student_id=sp.id,
                    submission_text=text_answer or None,
                    file_path=file_path,
                    original_filename=original_filename,
                    submitted_at=now,
                    is_late=is_late,
                    status="submitted",
                )
            )
        db.session.commit()
        flash("Assignment submitted successfully." + (" (Marked as Late Submission)" if is_late else ""), "success")
        return redirect(url_for("assignments.student_assignments"))

    assignments_list = (
        Assignment.query.filter(
            Assignment.department_id == sp.department_id,
            Assignment.semester_id == sp.semester_id,
            (Assignment.section_id.is_(None)) | (Assignment.section_id == sp.section_id),
        )
        .order_by(Assignment.due_date.asc())
        .all()
    )
    subs_map = {
        sub.assignment_id: sub
        for sub in AssignmentSubmission.query.filter_by(student_id=sp.id).all()
    }
    return render_template(
        "assignments/student.html",
        assignments=assignments_list,
        submissions=subs_map,
        now=now,
    )


@assignments_bp.route("/download/submission/<int:submission_id>")
@login_required
def download_submission(submission_id):
    sub = db.session.get(AssignmentSubmission, submission_id)
    if not sub or not sub.file_path:
        abort(404)

    # Strict access control: Admin, owning student, or owning assignment faculty
    authorized = False
    if current_user.is_admin:
        authorized = True
    elif current_user.is_student and current_user.student_profile and sub.student_id == current_user.student_profile.id:
        authorized = True
    elif current_user.is_faculty and current_user.faculty_profile and sub.assignment.faculty_id == current_user.faculty_profile.id:
        authorized = True

    if not authorized:
        abort(403)

    abs_path = resolve_safe_upload_path(sub.file_path)
    return send_file(abs_path, as_attachment=True, download_name=sub.original_filename or "submission")


@assignments_bp.route("/download/brief/<int:assignment_id>")
@login_required
def download_brief(assignment_id):
    assignment = db.session.get(Assignment, assignment_id)
    if not assignment or not assignment.attachment_path:
        abort(404)

    if current_user.is_student:
        sp = current_user.student_profile
        if (
            not sp
            or assignment.department_id != sp.department_id
            or assignment.semester_id != sp.semester_id
            or (assignment.section_id and assignment.section_id != sp.section_id)
        ):
            abort(403)
    elif current_user.is_faculty:
        fp = current_user.faculty_profile
        if not fp or assignment.faculty_id != fp.id:
            abort(403)
    elif not current_user.is_admin:
        abort(403)

    abs_path = resolve_safe_upload_path(assignment.attachment_path)
    return send_file(abs_path, as_attachment=True)
