from datetime import date, datetime
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from database.db import db
from database.models import (
    AttendanceRecord,
    AttendanceSession,
    Department,
    FacultySubjectAssignment,
    Section,
    Semester,
    StudentProfile,
    Subject,
    User,
)
from services.attendance_service import (
    faculty_can_manage_class,
    get_attendance_threshold,
    get_student_attendance_summary,
    record_class_attendance,
)
from services.security_utils import admin_required, faculty_required, student_required

attendance_bp = Blueprint("attendance", __name__, url_prefix="/attendance")


@attendance_bp.route("/faculty", methods=["GET", "POST"])
@login_required
@faculty_required
def faculty_attendance():
    fp = current_user.faculty_profile
    assignments = FacultySubjectAssignment.query.filter_by(faculty_id=fp.id, is_active=True).all()

    dept_id = request.values.get("department_id", type=int)
    sem_id = request.values.get("semester_id", type=int)
    sec_id = request.values.get("section_id", type=int)
    subj_id = request.values.get("subject_id", type=int)
    date_str = request.values.get("session_date", date.today().isoformat())
    mode = request.values.get("mode", "create")

    try:
        session_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        session_date = date.today()

    if not all([dept_id, sem_id, sec_id, subj_id]) and assignments:
        first = assignments[0]
        dept_id = dept_id or first.department_id
        sem_id = sem_id or first.semester_id
        sec_id = sec_id or first.section_id
        subj_id = subj_id or first.subject_id

    students = []
    existing_session = None
    existing_map = {}
    is_authorized = False

    if all([dept_id, sem_id, sec_id, subj_id]):
        is_authorized = faculty_can_manage_class(fp.id, subj_id, dept_id, sem_id, sec_id)
        if is_authorized:
            students = (
                StudentProfile.query.join(User)
                .filter(
                    User.is_active.is_(True),
                    StudentProfile.department_id == dept_id,
                    StudentProfile.semester_id == sem_id,
                    StudentProfile.section_id == sec_id,
                )
                .order_by(StudentProfile.roll_number)
                .all()
            )
            existing_session = AttendanceSession.query.filter_by(
                subject_id=subj_id,
                department_id=dept_id,
                semester_id=sem_id,
                section_id=sec_id,
                session_date=session_date,
            ).first()
            if existing_session:
                existing_map = {r.student_id: r.status for r in existing_session.records}

    if request.method == "POST":
        if not is_authorized:
            flash("You are not authorized to record attendance for this class/subject.", "danger")
            return redirect(url_for("attendance.faculty_attendance"))

        topic = request.form.get("topic", "").strip()
        is_cancelled = bool(request.form.get("is_cancelled"))
        allow_update = request.form.get("allow_update") == "1"

        student_statuses = {}
        for s in students:
            val = request.form.get(f"status_{s.id}", "Present")
            student_statuses[s.id] = "Present" if val == "Present" else "Absent"

        try:
            _, count = record_class_attendance(
                faculty_id=fp.id,
                marker_user_id=current_user.id,
                subject_id=subj_id,
                department_id=dept_id,
                semester_id=sem_id,
                section_id=sec_id,
                session_date=session_date,
                student_statuses=student_statuses,
                topic=topic or None,
                is_cancelled=is_cancelled,
                allow_update=allow_update,
            )
            if is_cancelled:
                flash(f"Session on {session_date.isoformat()} marked as Cancelled (excluded from conducted classes).", "info")
            else:
                flash(f"Attendance saved for {count} student(s) on {session_date.isoformat()}.", "success")
            return redirect(
                url_for(
                    "attendance.faculty_attendance",
                    department_id=dept_id,
                    semester_id=sem_id,
                    section_id=sec_id,
                    subject_id=subj_id,
                    session_date=session_date.isoformat(),
                    mode="edit",
                )
            )
        except ValueError as exc:
            flash(str(exc), "danger")

    recent_sessions = (
        AttendanceSession.query.filter_by(faculty_id=fp.id)
        .order_by(AttendanceSession.session_date.desc())
        .limit(20)
        .all()
    )

    # Shortage alerts for selected students
    threshold = get_attendance_threshold()
    shortage_ids = set()
    if subj_id:
        for s in students:
            summary = get_student_attendance_summary(s.id)
            subj_row = next((r for r in summary["subjects"] if r["subject"].id == subj_id), None)
            if subj_row and subj_row["is_shortage"]:
                shortage_ids.add(s.id)

    return render_template(
        "attendance/faculty.html",
        assignments=assignments,
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        sections=Section.query.filter_by(is_active=True).order_by(Section.name).all(),
        subjects=Subject.query.filter_by(is_active=True).order_by(Subject.code).all(),
        selected={"department_id": dept_id, "semester_id": sem_id, "section_id": sec_id, "subject_id": subj_id, "session_date": session_date.isoformat()},
        students=students,
        existing_session=existing_session,
        existing_map=existing_map,
        is_authorized=is_authorized,
        mode=mode,
        recent_sessions=recent_sessions,
        shortage_ids=shortage_ids,
        threshold=threshold,
    )


@attendance_bp.route("/student")
@login_required
@student_required
def student_attendance():
    sp = current_user.student_profile
    summary = get_student_attendance_summary(sp.id)

    subject_id_filter = request.args.get("subject_id", type=int)
    history_query = (
        AttendanceRecord.query.join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .filter(AttendanceRecord.student_id == sp.id, AttendanceSession.is_cancelled.is_(False))
    )
    if subject_id_filter:
        history_query = history_query.filter(AttendanceRecord.subject_id == subject_id_filter)
    history = history_query.order_by(AttendanceRecord.attendance_date.desc()).limit(100).all()

    return render_template(
        "attendance/student.html",
        profile=sp,
        summary=summary,
        history=history,
        subject_id_filter=subject_id_filter,
    )


@attendance_bp.route("/admin")
@login_required
@admin_required
def admin_attendance():
    sessions = AttendanceSession.query.order_by(AttendanceSession.session_date.desc()).limit(50).all()
    threshold = get_attendance_threshold()
    shortage_students = []
    for sp in StudentProfile.query.order_by(StudentProfile.roll_number).all():
        summary = get_student_attendance_summary(sp.id)
        if summary["overall"]["conducted"] > 0 and summary["overall"]["is_shortage"]:
            shortage_students.append({"student": sp, "overall": summary["overall"]})

    return render_template(
        "attendance/admin.html",
        sessions=sessions,
        shortage_students=shortage_students,
        threshold=threshold,
    )
