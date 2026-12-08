from datetime import date
from typing import Optional

from database.db import db
from database.models import (
    AttendanceRecord,
    AttendanceSession,
    FacultySubjectAssignment,
    InstitutionSettings,
    Notification,
    StudentProfile,
    Subject,
)
from services.notification_service import create_notification


def get_attendance_threshold() -> float:
    settings = InstitutionSettings.query.first()
    return float(settings.attendance_threshold) if settings else 75.0


def faculty_can_manage_class(faculty_id: int, subject_id: int, department_id: int, semester_id: int, section_id: int) -> bool:
    assignment = FacultySubjectAssignment.query.filter_by(
        faculty_id=faculty_id,
        subject_id=subject_id,
        department_id=department_id,
        semester_id=semester_id,
        section_id=section_id,
        is_active=True,
    ).first()
    return assignment is not None


def record_class_attendance(
    faculty_id: int,
    marker_user_id: int,
    subject_id: int,
    department_id: int,
    semester_id: int,
    section_id: int,
    session_date: date,
    student_statuses: dict[int, str],
    topic: Optional[str] = None,
    is_cancelled: bool = False,
    allow_update: bool = False,
):
    """Record or update attendance for a class session.

    Cancelled classes are stored on the session (`is_cancelled=True`) and are
    excluded from conducted class counts and attendance percentages.
    Prevents duplicate records for the same student, subject, and date.
    """
    existing_session = AttendanceSession.query.filter_by(
        subject_id=subject_id,
        department_id=department_id,
        semester_id=semester_id,
        section_id=section_id,
        session_date=session_date,
    ).first()

    if existing_session and not allow_update:
        raise ValueError(
            f"Attendance for this subject and section on {session_date.isoformat()} has already been recorded. "
            "Use the Edit Attendance mode to make authorized corrections."
        )

    if existing_session:
        session = existing_session
        session.topic = topic or session.topic
        session.is_cancelled = is_cancelled
    else:
        session = AttendanceSession(
            subject_id=subject_id,
            faculty_id=faculty_id,
            department_id=department_id,
            semester_id=semester_id,
            section_id=section_id,
            session_date=session_date,
            topic=topic,
            is_cancelled=is_cancelled,
        )
        db.session.add(session)
        db.session.flush()

    if is_cancelled:
        # Remove any existing attendance records for a cancelled session so it is not counted
        AttendanceRecord.query.filter_by(session_id=session.id).delete()
        db.session.commit()
        return session, 0

    threshold = get_attendance_threshold()
    subject = db.session.get(Subject, subject_id)
    updated_count = 0

    for student_id, raw_status in student_statuses.items():
        status = "Present" if raw_status == "Present" else "Absent"
        existing_rec = AttendanceRecord.query.filter_by(
            student_id=student_id,
            subject_id=subject_id,
            attendance_date=session_date,
        ).first()

        if existing_rec:
            if not allow_update:
                raise ValueError(
                    f"Duplicate attendance detected for student ID {student_id} on {session_date.isoformat()}."
                )
            existing_rec.status = status
            existing_rec.session_id = session.id
            existing_rec.marked_by = marker_user_id
        else:
            db.session.add(
                AttendanceRecord(
                    session_id=session.id,
                    student_id=student_id,
                    subject_id=subject_id,
                    attendance_date=session_date,
                    status=status,
                    marked_by=marker_user_id,
                )
            )
        updated_count += 1

    db.session.commit()

    # Check attendance shortage after commit and notify affected students if below threshold
    if subject:
        for student_id, status in student_statuses.items():
            if status == "Absent":
                summary = get_student_subject_attendance(student_id, subject_id)
                if summary["conducted"] >= 3 and summary["percentage"] < threshold:
                    student = db.session.get(StudentProfile, student_id)
                    if student:
                        alert_title = f"Low Attendance Alert: {subject.code}"
                        existing_unread = Notification.query.filter_by(
                            user_id=student.user_id,
                            title=alert_title,
                            category="attendance",
                            is_read=False,
                        ).first()
                        if not existing_unread:
                            create_notification(
                                user_id=student.user_id,
                                title=alert_title,
                                message=(
                                    f"Your attendance in {subject.name} ({subject.code}) is "
                                    f"{summary['percentage']:.1f}%, which is below the required {threshold:.0f}%."
                                ),
                                category="attendance",
                                link_url="/attendance/student",
                                commit=True,
                            )

    return session, updated_count


def get_student_subject_attendance(student_id: int, subject_id: int) -> dict:
    """Calculate conducted, present, absent, and percentage for a single student & subject.

    Excludes cancelled sessions (`AttendanceSession.is_cancelled == False`).
    """
    records = (
        AttendanceRecord.query.join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .filter(
            AttendanceRecord.student_id == student_id,
            AttendanceRecord.subject_id == subject_id,
            AttendanceSession.is_cancelled.is_(False),
        )
        .all()
    )
    conducted = len(records)
    present = sum(1 for r in records if r.status == "Present")
    absent = conducted - present
    pct = round((present / conducted) * 100.0, 2) if conducted > 0 else 0.0
    return {
        "conducted": conducted,
        "present": present,
        "absent": absent,
        "percentage": pct,
    }


def get_student_attendance_summary(student_id: int) -> dict:
    """Return overall and subject-wise attendance analytics for a student."""
    student = db.session.get(StudentProfile, student_id)
    if not student:
        return {"overall": {"conducted": 0, "present": 0, "absent": 0, "percentage": 0.0}, "subjects": [], "threshold": get_attendance_threshold()}

    threshold = get_attendance_threshold()
    subjects = Subject.query.filter_by(
        department_id=student.department_id,
        semester_id=student.semester_id,
        is_active=True,
    ).order_by(Subject.code).all()

    # Also include any subject with attendance records for this student
    record_subject_ids = {
        r.subject_id
        for r in AttendanceRecord.query.filter_by(student_id=student_id).all()
    }
    subj_map = {s.id: s for s in subjects}
    for sid in record_subject_ids:
        if sid not in subj_map:
            s = db.session.get(Subject, sid)
            if s:
                subj_map[sid] = s

    subject_rows = []
    total_conducted = 0
    total_present = 0

    for subj in sorted(subj_map.values(), key=lambda x: x.code):
        stats = get_student_subject_attendance(student_id, subj.id)
        total_conducted += stats["conducted"]
        total_present += stats["present"]
        is_shortage = stats["conducted"] > 0 and stats["percentage"] < threshold
        subject_rows.append(
            {
                "subject": subj,
                "conducted": stats["conducted"],
                "present": stats["present"],
                "absent": stats["absent"],
                "percentage": stats["percentage"],
                "is_shortage": is_shortage,
            }
        )

    overall_pct = round((total_present / total_conducted) * 100.0, 2) if total_conducted > 0 else 0.0
    return {
        "threshold": threshold,
        "overall": {
            "conducted": total_conducted,
            "present": total_present,
            "absent": total_conducted - total_present,
            "percentage": overall_pct,
            "is_shortage": total_conducted > 0 and overall_pct < threshold,
        },
        "subjects": subject_rows,
    }
