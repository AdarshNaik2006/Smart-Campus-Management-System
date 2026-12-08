from datetime import date
from database.models import Department, Notification, Section, Semester, StudentProfile, Subject
from services.attendance_service import get_student_attendance_summary, record_class_attendance
from tests.conftest import login_as


def test_attendance_recording_duplicate_prevention_cancelled_and_shortage(client):
    cse = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    sec_a = Section.query.filter_by(name="A").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    s1 = StudentProfile.query.filter_by(roll_number="CSE001").first()

    login_as(client, "faculty@test.edu", "FacultyPass123!")

    # Session 1: Present via HTTP POST
    resp1 = client.post(
        "/attendance/faculty",
        data={
            "department_id": cse.id,
            "semester_id": sem5.id,
            "section_id": sec_a.id,
            "subject_id": cs501.id,
            "session_date": "2026-11-01",
            "allow_update": "0",
            "topic": "Intro to SE",
            f"status_{s1.id}": "Present",
        },
        follow_redirects=True,
    )
    assert resp1.status_code == 200
    assert b"Attendance saved for 1 student" in resp1.data

    # Duplicate session without allow_update must fail
    resp_dup = client.post(
        "/attendance/faculty",
        data={
            "department_id": cse.id,
            "semester_id": sem5.id,
            "section_id": sec_a.id,
            "subject_id": cs501.id,
            "session_date": "2026-11-01",
            "allow_update": "0",
            f"status_{s1.id}": "Absent",
        },
        follow_redirects=True,
    )
    assert b"already been recorded" in resp_dup.data

    # Session 2 & 3: Absent -> triggers shortage (<75% since 1/3 = 33.3%)
    for d in ("2026-11-02", "2026-11-03"):
        client.post(
            "/attendance/faculty",
            data={
                "department_id": cse.id,
                "semester_id": sem5.id,
                "section_id": sec_a.id,
                "subject_id": cs501.id,
                "session_date": d,
                "allow_update": "0",
                f"status_{s1.id}": "Absent",
            },
            follow_redirects=True,
        )

    # Session 4: Cancelled class -> MUST NOT count as conducted
    client.post(
        "/attendance/faculty",
        data={
            "department_id": cse.id,
            "semester_id": sem5.id,
            "section_id": sec_a.id,
            "subject_id": cs501.id,
            "session_date": "2026-11-04",
            "allow_update": "0",
            "is_cancelled": "1",
            f"status_{s1.id}": "Present",
        },
        follow_redirects=True,
    )

    summary = get_student_attendance_summary(s1.id)
    assert summary["overall"]["conducted"] == 3
    assert summary["overall"]["present"] == 1
    assert summary["overall"]["absent"] == 2
    assert round(summary["overall"]["percentage"], 1) == 33.3
    assert summary["overall"]["is_shortage"] is True

    # Verify shortage notification created for student
    notif = Notification.query.filter_by(user_id=s1.user_id, category="attendance").first()
    assert notif is not None

    # Authorized edit on 2026-11-02 from Absent to Present -> 2/3 = 66.67%
    client.post(
        "/attendance/faculty",
        data={
            "department_id": cse.id,
            "semester_id": sem5.id,
            "section_id": sec_a.id,
            "subject_id": cs501.id,
            "session_date": "2026-11-02",
            "allow_update": "1",
            f"status_{s1.id}": "Present",
        },
        follow_redirects=True,
    )
    summary_after = get_student_attendance_summary(s1.id)
    assert summary_after["overall"]["present"] == 2
    assert round(summary_after["overall"]["percentage"], 2) == 66.67
    client.get("/logout", follow_redirects=True)

    # Student views attendance page
    login_as(client, "student1@test.edu", "StudentPass123!")
    stud_resp = client.get("/attendance/student")
    assert stud_resp.status_code == 200
    assert b"66.67%" in stud_resp.data
    assert b"Attendance Shortage Warning" in stud_resp.data
