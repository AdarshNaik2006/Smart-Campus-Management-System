from datetime import date, datetime, timedelta
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required

from database.db import db
from database.models import (
    Complaint,
    ComplaintHistory,
    Department,
    FacultyProfile,
    Role,
    User,
)
from services.notification_service import create_notification
from services.security_utils import resolve_safe_upload_path, role_required, save_uploaded_file, student_required

complaints_bp = Blueprint("complaints", __name__, url_prefix="/complaints")

COMPLAINT_STATUSES = [
    "Submitted",
    "Under Review",
    "Assigned",
    "In Progress",
    "Resolved",
    "Rejected",
]

COMPLAINT_CATEGORIES = [
    "Academic",
    "Infrastructure",
    "Hostel",
    "Transport",
    "Examination",
    "Library",
    "Faculty",
    "Other",
]


def _generate_complaint_code() -> str:
    year = date.today().year
    latest = Complaint.query.order_by(Complaint.id.desc()).first()
    seq = (latest.id + 1) if latest else 1
    code = f"CMP-{year}-{seq:04d}"
    while Complaint.query.filter_by(complaint_code=code).first():
        seq += 1
        code = f"CMP-{year}-{seq:04d}"
    return code


@complaints_bp.route("/student", methods=["GET", "POST"])
@login_required
@student_required
def student_complaints():
    sp = current_user.student_profile

    if request.method == "POST":
        category = request.form.get("category", "").strip()
        subject_title = request.form.get("subject_title", "").strip()
        description = request.form.get("description", "").strip()
        file_obj = request.files.get("attachment")

        if not category or category not in COMPLAINT_CATEGORIES or not subject_title or not description:
            flash("Valid category, title, and description are required.", "danger")
            return redirect(url_for("complaints.student_complaints"))

        file_path = None
        original_filename = None
        if file_obj and file_obj.filename:
            try:
                file_path, original_filename, _ = save_uploaded_file(
                    file_obj, "complaints", current_app.config["ALLOWED_COMPLAINT_EXTENSIONS"]
                )
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("complaints.student_complaints"))

        comp = Complaint(
            complaint_code=_generate_complaint_code(),
            student_id=sp.id,
            category=category,
            subject_title=subject_title,
            description=description,
            attachment_path=file_path,
            original_filename=original_filename,
            department_id=sp.department_id,
            status="Submitted",
            due_date=date.today() + timedelta(days=7),
        )
        db.session.add(comp)
        db.session.flush()

        db.session.add(
            ComplaintHistory(
                complaint_id=comp.id,
                status="Submitted",
                comment="Complaint submitted by student.",
                updated_by=current_user.id,
            )
        )

        # Notify Admins
        admin_role = Role.query.filter_by(name="admin").first()
        if admin_role:
            for admin_user in User.query.filter_by(role_id=admin_role.id, is_active=True).all():
                create_notification(
                    user_id=admin_user.id,
                    title=f"New Complaint: {comp.complaint_code}",
                    message=f"{category}: {subject_title}",
                    category="complaint",
                    link_url="/complaints/manage",
                )

        db.session.commit()
        flash(f"Complaint submitted with tracking ID {comp.complaint_code}.", "success")
        return redirect(url_for("complaints.student_complaints"))

    complaints = (
        Complaint.query.filter_by(student_id=sp.id)
        .order_by(Complaint.created_at.desc())
        .all()
    )
    return render_template(
        "complaints/student.html",
        complaints=complaints,
        categories=COMPLAINT_CATEGORIES,
    )


@complaints_bp.route("/manage", methods=["GET", "POST"])
@login_required
@role_required("admin", "faculty")
def manage_complaints():
    status_filter = request.args.get("status", "").strip()
    overdue_only = request.args.get("overdue") == "1"
    today = date.today()

    if request.method == "POST":
        comp_id = request.form.get("complaint_id", type=int)
        comp = db.session.get(Complaint, comp_id)
        if not comp:
            flash("Complaint not found.", "danger")
            return redirect(url_for("complaints.manage_complaints"))

        if current_user.is_faculty and comp.assigned_to_user_id != current_user.id:
            abort(403)

        new_status = request.form.get("status", comp.status).strip()
        if new_status not in COMPLAINT_STATUSES:
            new_status = comp.status
        comment = request.form.get("comment", "").strip() or f"Status updated to {new_status}."

        if current_user.is_admin:
            dept_id = request.form.get("department_id", type=int)
            assignee_id = request.form.get("assigned_to_user_id", type=int)
            if dept_id:
                comp.department_id = dept_id
            if assignee_id:
                comp.assigned_to_user_id = assignee_id
                if new_status == "Submitted":
                    new_status = "Assigned"
                create_notification(
                    user_id=assignee_id,
                    title=f"Complaint Assigned: {comp.complaint_code}",
                    message=f"You have been assigned complaint: {comp.subject_title}",
                    category="complaint",
                    link_url="/complaints/manage",
                )

        comp.status = new_status
        if new_status in ("Resolved", "Rejected"):
            comp.resolution_notes = comment

        db.session.add(
            ComplaintHistory(
                complaint_id=comp.id,
                status=new_status,
                comment=comment,
                updated_by=current_user.id,
            )
        )

        create_notification(
            user_id=comp.student.user_id,
            title=f"Complaint {comp.complaint_code}: {new_status}",
            message=comment[:160],
            category="complaint",
            link_url="/complaints/student",
        )
        db.session.commit()
        flash(f"Complaint {comp.complaint_code} updated to '{new_status}'.", "success")
        return redirect(url_for("complaints.manage_complaints"))

    query = Complaint.query
    if current_user.is_faculty:
        query = query.filter(Complaint.assigned_to_user_id == current_user.id)
    if status_filter:
        query = query.filter(Complaint.status == status_filter)
    if overdue_only:
        query = query.filter(
            Complaint.due_date.isnot(None),
            Complaint.due_date < today,
            ~Complaint.status.in_(["Resolved", "Rejected"]),
        )

    complaints_list = query.order_by(Complaint.created_at.desc()).all()
    faculty_users = (
        User.query.join(FacultyProfile, User.id == FacultyProfile.user_id)
        .filter(User.is_active.is_(True))
        .order_by(User.full_name)
        .all()
    )

    return render_template(
        "complaints/manage.html",
        complaints=complaints_list,
        statuses=COMPLAINT_STATUSES,
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        faculty_users=faculty_users,
        status_filter=status_filter,
        overdue_only=overdue_only,
        today=today,
    )


@complaints_bp.route("/download/<int:complaint_id>")
@login_required
def download_attachment(complaint_id):
    comp = db.session.get(Complaint, complaint_id)
    if not comp or not comp.attachment_path:
        abort(404)
    authorized = (
        current_user.is_admin
        or (current_user.is_student and current_user.student_profile and comp.student_id == current_user.student_profile.id)
        or (current_user.is_faculty and comp.assigned_to_user_id == current_user.id)
    )
    if not authorized:
        abort(403)
    abs_path = resolve_safe_upload_path(comp.attachment_path)
    return send_file(abs_path, as_attachment=True, download_name=comp.original_filename or "attachment")
