from datetime import date, datetime, timezone
from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from database.models import (
    Announcement,
    Assignment,
    AssignmentSubmission,
    NoticeRecipient,
    Timetable,
)
from services.attendance_service import get_student_attendance_summary
from services.marks_service import evaluate_rule_based_student_support, get_student_marks_summary
from services.security_utils import student_required
from services.vtu_grading_service import get_student_vtu_grade_card

student_bp = Blueprint("student", __name__, url_prefix="/student")


@student_bp.route("/dashboard")
@login_required
@student_required
def dashboard():
    profile = current_user.student_profile
    if not profile:
        flash("Student profile is not configured. Contact Administrator.", "danger")
        return redirect(url_for("auth.logout"))

    today = date.today()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    weekday_name = today.strftime("%A")

    attendance_summary = get_student_attendance_summary(profile.id)
    marks_summary = get_student_marks_summary(profile.id)
    sgpa_info = None
    if profile.semester_id is not None:
        vtu_grade_card = get_student_vtu_grade_card(profile.id, semester_id=profile.semester_id)
        for sem_card in vtu_grade_card["semesters"]:
            if sem_card["semester"] and sem_card["semester"].id == profile.semester_id:
                sgpa_info = sem_card["sgpa_summary"]
                break
    current_sgpa = sgpa_info["sgpa"] if sgpa_info else None
    current_sgpa_provisional = sgpa_info["is_provisional"] if sgpa_info else False
    current_sgpa_unavailable = bool(sgpa_info is not None and current_sgpa is None)
    support_status = evaluate_rule_based_student_support(profile.id)

    todays_classes = (
        Timetable.query.filter_by(
            department_id=profile.department_id,
            semester_id=profile.semester_id,
            section_id=profile.section_id,
            day_of_week=weekday_name,
        )
        .order_by(Timetable.start_time.asc())
        .all()
    )

    # Pending assignments for student's dept/sem/(all sections or student's section)
    all_assignments = (
        Assignment.query.filter(
            Assignment.department_id == profile.department_id,
            Assignment.semester_id == profile.semester_id,
            (Assignment.section_id.is_(None)) | (Assignment.section_id == profile.section_id),
        )
        .order_by(Assignment.due_date.asc())
        .all()
    )
    submitted_ids = {
        sub.assignment_id
        for sub in AssignmentSubmission.query.filter_by(student_id=profile.id).all()
    }
    pending_assignments = [a for a in all_assignments if a.id not in submitted_ids]

    # Relevant published notices
    relevant_notices = (
        Announcement.query.filter(
            Announcement.status == "published",
            Announcement.publish_date <= today,
            (Announcement.expiry_date.is_(None)) | (Announcement.expiry_date >= today),
            (
                (Announcement.target_all.is_(True))
                | (
                    ((Announcement.target_department_id.is_(None)) | (Announcement.target_department_id == profile.department_id))
                    & ((Announcement.target_semester_id.is_(None)) | (Announcement.target_semester_id == profile.semester_id))
                    & ((Announcement.target_section_id.is_(None)) | (Announcement.target_section_id == profile.section_id))
                )
            ),
        )
        .order_by(Announcement.is_important.desc(), Announcement.publish_date.desc())
        .limit(6)
        .all()
    )

    upcoming_deadlines = [
        n for n in relevant_notices if n.deadline_date and n.deadline_date >= today
    ]
    upcoming_deadlines.sort(key=lambda n: n.deadline_date)

    return render_template(
        "student/dashboard.html",
        profile=profile,
        attendance_summary=attendance_summary,
        marks_summary=marks_summary,
        current_sgpa=current_sgpa,
        current_sgpa_provisional=current_sgpa_provisional,
        current_sgpa_unavailable=current_sgpa_unavailable,
        support_status=support_status,
        todays_classes=todays_classes,
        weekday_name=weekday_name,
        pending_assignments=pending_assignments,
        relevant_notices=relevant_notices,
        upcoming_deadlines=upcoming_deadlines,
        now=now,
    )


@student_bp.route("/profile")
@login_required
@student_required
def profile():
    sp = current_user.student_profile
    return render_template("student/profile.html", profile=sp)
