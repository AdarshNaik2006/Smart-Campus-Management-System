from datetime import date, datetime, timezone
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from database.db import db
from database.models import (
    Announcement,
    Assignment,
    AssignmentSubmission,
    AttendanceSession,
    FacultySubjectAssignment,
    StudentProfile,
    Timetable,
)
from services.attendance_service import get_student_attendance_summary
from services.marks_service import evaluate_rule_based_student_support, get_student_marks_summary
from services.security_utils import faculty_required

faculty_bp = Blueprint("faculty", __name__, url_prefix="/faculty")


@faculty_bp.route("/dashboard")
@login_required
@faculty_required
def dashboard():
    fp = current_user.faculty_profile
    if not fp:
        flash("Faculty profile is not configured. Contact Administrator.", "danger")
        return redirect(url_for("auth.logout"))

    today = date.today()
    weekday_name = today.strftime("%A")

    assignments_map = FacultySubjectAssignment.query.filter_by(
        faculty_id=fp.id, is_active=True
    ).all()

    todays_classes = (
        Timetable.query.filter_by(faculty_id=fp.id, day_of_week=weekday_name)
        .order_by(Timetable.start_time.asc())
        .all()
    )

    faculty_assignments = Assignment.query.filter_by(faculty_id=fp.id).order_by(Assignment.due_date.asc()).all()
    pending_eval_count = (
        AssignmentSubmission.query.join(Assignment, AssignmentSubmission.assignment_id == Assignment.id)
        .filter(Assignment.faculty_id == fp.id, AssignmentSubmission.status == "submitted")
        .count()
    )

    recent_sessions = (
        AttendanceSession.query.filter_by(faculty_id=fp.id)
        .order_by(AttendanceSession.session_date.desc())
        .limit(5)
        .all()
    )

    recent_notices = (
        Announcement.query.filter(
            Announcement.status == "published",
            Announcement.publish_date <= today,
            (Announcement.target_all.is_(True)) | (Announcement.target_department_id == fp.department_id),
        )
        .order_by(Announcement.publish_date.desc())
        .limit(5)
        .all()
    )

    # Summarize class students and rule-based alerts for assigned classes
    seen_students = {}
    for fa in assignments_map:
        studs = StudentProfile.query.filter_by(
            department_id=fa.department_id,
            semester_id=fa.semester_id,
            section_id=fa.section_id,
        ).all()
        for s in studs:
            if s.id not in seen_students:
                seen_students[s.id] = s

    low_attendance_count = 0
    low_marks_count = 0
    for s in seen_students.values():
        sup = evaluate_rule_based_student_support(s.id)
        if any("attendance" in r.lower() for r in sup["reasons"]):
            low_attendance_count += 1
        if any("marks" in r.lower() or "low performance" in r.lower() for r in sup["reasons"]):
            low_marks_count += 1

    return render_template(
        "faculty/dashboard.html",
        profile=fp,
        subject_assignments=assignments_map,
        todays_classes=todays_classes,
        weekday_name=weekday_name,
        faculty_assignments=faculty_assignments,
        pending_eval_count=pending_eval_count,
        recent_sessions=recent_sessions,
        recent_notices=recent_notices,
        total_assigned_students=len(seen_students),
        low_attendance_count=low_attendance_count,
        low_marks_count=low_marks_count,
    )


@faculty_bp.route("/profile", methods=["GET", "POST"])
@login_required
@faculty_required
def profile():
    fp = current_user.faculty_profile
    if request.method == "POST":
        current_user.phone = request.form.get("phone", "").strip() or None
        fp.qualification = request.form.get("qualification", "").strip() or None
        fp.specialization = request.form.get("specialization", "").strip() or None
        fp.office_room = request.form.get("office_room", "").strip() or None
        db.session.commit()
        flash("Profile updated successfully.", "success")
        return redirect(url_for("faculty.profile"))

    return render_template("faculty/profile.html", profile=fp)


@faculty_bp.route("/performance")
@login_required
@faculty_required
def student_performance():
    fp = current_user.faculty_profile
    assignments_map = FacultySubjectAssignment.query.filter_by(faculty_id=fp.id, is_active=True).all()
    selected_assign_id = request.args.get("assignment_id", type=int)

    if selected_assign_id:
        selected_assign = next((a for a in assignments_map if a.id == selected_assign_id), None)
    else:
        selected_assign = assignments_map[0] if assignments_map else None

    student_rows = []
    chart_labels = []
    chart_attendance = []
    chart_marks = []

    if selected_assign:
        students = (
            StudentProfile.query.filter_by(
                department_id=selected_assign.department_id,
                semester_id=selected_assign.semester_id,
                section_id=selected_assign.section_id,
            )
            .order_by(StudentProfile.roll_number)
            .all()
        )
        for s in students:
            att = get_student_attendance_summary(s.id)
            marks = get_student_marks_summary(s.id)
            support = evaluate_rule_based_student_support(s.id)
            subj_att = next((x for x in att["subjects"] if x["subject"].id == selected_assign.subject_id), None)
            subj_marks = next((x for x in marks["subjects"] if x["subject"].id == selected_assign.subject_id), None)

            subject_marks_val = subj_marks["percentage"] if subj_marks else 0.0
            overall_marks_val = (
                marks["overall_percentage"]
                if marks["total_max"] > 0 or not marks["records"]
                else None
            )

            student_rows.append(
                {
                    "student": s,
                    "overall_att": att["overall"]["percentage"],
                    "subject_att": subj_att["percentage"] if subj_att else 0.0,
                    "overall_marks": overall_marks_val,
                    "subject_marks": subject_marks_val,
                    "support": support,
                }
            )
            chart_labels.append(s.roll_number)
            chart_attendance.append(subj_att["percentage"] if subj_att else 0.0)
            chart_marks.append(subject_marks_val)

    return render_template(
        "faculty/performance.html",
        subject_assignments=assignments_map,
        selected_assign=selected_assign,
        student_rows=student_rows,
        chart_labels=chart_labels,
        chart_attendance=chart_attendance,
        chart_marks=chart_marks,
    )
