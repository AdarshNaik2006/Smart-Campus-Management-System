import pytest

from database.db import db
from database.models import Assessment, Role, StudentMark, StudentProfile, Subject, User
from services.marks_service import get_student_marks_summary, save_assessment_marks
from tests.conftest import login_as


def test_special_status_is_visible_but_excluded_from_numeric_summary(app):
    with app.app_context():
        student = StudentProfile.query.filter_by(roll_number="CSE001").first()
        assessment1 = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        assessment2 = Assessment(
            name="IA-2",
            assessment_type_id=assessment1.assessment_type_id,
            subject_id=assessment1.subject_id,
            semester_id=assessment1.semester_id,
            academic_year_id=assessment1.academic_year_id,
            max_marks=assessment1.max_marks,
            passing_marks=assessment1.passing_marks,
            created_by=admin.id,
        )
        db.session.add(assessment2)
        db.session.commit()

        save_assessment_marks(
            assessment1.id, {student.id: (24.0, "Present")}, admin.id
        )
        save_assessment_marks(
            assessment2.id, {student.id: (0.0, "Absent", "AB")}, admin.id
        )

        summary = get_student_marks_summary(student.id)

        assert summary["total_obtained"] == 24.0
        assert summary["total_max"] == 30.0
        assert summary["overall_percentage"] == 80.0
        assert len(summary["records"]) == 2

        absent_record = next(
            record for record in summary["records"]
            if record["mark"].status_code == "AB"
        )
        assert absent_record["percentage"] is None


@pytest.mark.parametrize("invalid_score", [float("nan"), float("inf"), float("-inf")])
def test_save_assessment_marks_rejects_non_finite_values(app, invalid_score):
    with app.app_context():
        student = StudentProfile.query.filter_by(roll_number="CSE001").first()
        assessment = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        with pytest.raises(ValueError):
            save_assessment_marks(
                assessment.id, {student.id: (invalid_score, None)}, admin.id
            )

        assert StudentMark.query.filter_by(
            assessment_id=assessment.id, student_id=student.id
        ).first() is None


def test_save_assessment_marks_rejects_nonzero_score_with_special_status(app):
    with app.app_context():
        student = StudentProfile.query.filter_by(roll_number="CSE001").first()
        assessment = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        with pytest.raises(ValueError):
            save_assessment_marks(
                assessment.id, {student.id: (10.0, None, "AB")}, admin.id
            )


def test_save_assessment_marks_rolls_back_all_changes_on_validation_error(app):
    with app.app_context():
        student1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
        student2 = StudentProfile.query.filter_by(roll_number="ECE001").first()
        assessment = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        db.session.add_all([
            StudentMark(
                assessment_id=assessment.id,
                student_id=student1.id,
                marks_obtained=5.0,
                entered_by=admin.id,
            ),
            StudentMark(
                assessment_id=assessment.id,
                student_id=student2.id,
                marks_obtained=6.0,
                entered_by=admin.id,
            ),
        ])
        db.session.commit()

        with pytest.raises(ValueError):
            save_assessment_marks(
                assessment.id,
                {
                    student1.id: (20.0, "Updated"),
                    student2.id: (35.0, "Invalid"),
                },
                admin.id,
            )

        db.session.expire_all()

        mark1 = StudentMark.query.filter_by(
            assessment_id=assessment.id, student_id=student1.id
        ).first()
        mark2 = StudentMark.query.filter_by(
            assessment_id=assessment.id, student_id=student2.id
        ).first()

        assert mark1.marks_obtained == 5.0
        assert mark2.marks_obtained == 6.0


def test_analytics_normal_numeric_marks(client):
    student = StudentProfile.query.filter_by(roll_number="CSE001").first()
    assessment = Assessment.query.filter_by(name="IA-1").first()
    admin = User.query.filter_by(email="admin@test.edu").first()

    save_assessment_marks(assessment.id, {student.id: (24.0, "Good")}, admin.id)

    login_as(client, "admin@test.edu", "AdminPass123!")
    resp = client.get("/analytics/")
    assert resp.status_code == 200
    assert b'labels: ["CS501"]' in resp.data
    assert b"data: [80.0]" in resp.data


@pytest.mark.parametrize("status_code", ["AB", "IC", "W", "AU"])
def test_analytics_handles_special_status_only_marks_safely(client, status_code):
    student = StudentProfile.query.filter_by(roll_number="CSE001").first()
    assessment = Assessment.query.filter_by(name="IA-1").first()
    admin = User.query.filter_by(email="admin@test.edu").first()

    save_assessment_marks(assessment.id, {student.id: (0.0, f"Status {status_code}", status_code)}, admin.id)

    login_as(client, "admin@test.edu", "AdminPass123!")
    resp = client.get("/analytics/")
    assert resp.status_code == 200
    # Subject with only special statuses has no numeric marks and must not crash or plot 0.0
    assert b"labels: []" in resp.data
    assert b"0 / 2 students" in resp.data or b"0 / " in resp.data


def test_analytics_mixed_numeric_and_special_status_subjects(client):
    student = StudentProfile.query.filter_by(roll_number="CSE001").first()
    ia1 = Assessment.query.filter_by(name="IA-1").first()
    admin = User.query.filter_by(email="admin@test.edu").first()

    ia2_cs501 = Assessment(
        name="IA-2",
        assessment_type_id=ia1.assessment_type_id,
        subject_id=ia1.subject_id,
        semester_id=ia1.semester_id,
        academic_year_id=ia1.academic_year_id,
        max_marks=30.0,
        passing_marks=12.0,
        created_by=admin.id,
    )
    cs502 = Subject(
        code="CS502",
        name="Special Status Only Subject",
        department_id=student.department_id,
        semester_id=student.semester_id,
        credits=3,
    )
    db.session.add_all([ia2_cs501, cs502])
    db.session.flush()

    cs502_ia1 = Assessment(
        name="CS502 IA-1",
        assessment_type_id=ia1.assessment_type_id,
        subject_id=cs502.id,
        semester_id=student.semester_id,
        academic_year_id=ia1.academic_year_id,
        max_marks=30.0,
        passing_marks=12.0,
        created_by=admin.id,
    )
    db.session.add(cs502_ia1)
    db.session.commit()

    # CS501 has numeric (24/30 -> 80.0%) + AB; CS502 has only IC (percentage=None)
    save_assessment_marks(ia1.id, {student.id: (24.0, "Numeric")}, admin.id)
    save_assessment_marks(ia2_cs501.id, {student.id: (0.0, "Absent", "AB")}, admin.id)
    save_assessment_marks(cs502_ia1.id, {student.id: (0.0, "Incomplete", "IC")}, admin.id)

    login_as(client, "admin@test.edu", "AdminPass123!")
    resp = client.get("/analytics/")
    assert resp.status_code == 200
    assert b'labels: ["CS501"]' in resp.data
    assert b"CS502" not in resp.data
    assert b"data: [80.0]" in resp.data


def test_analytics_subject_average_excludes_special_status_students(client):
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    ia1 = Assessment.query.filter_by(name="IA-1").first()
    admin = User.query.filter_by(email="admin@test.edu").first()
    stud_role = Role.query.filter_by(name="student").first()

    u2 = User(email="student3@test.edu", full_name="Student Three", role_id=stud_role.id, is_active=True)
    u2.set_password("StudentPass123!")
    db.session.add(u2)
    db.session.flush()
    stud2 = StudentProfile(
        user_id=u2.id,
        roll_number="CSE002",
        department_id=stud1.department_id,
        semester_id=stud1.semester_id,
        section_id=stud1.section_id,
        academic_year_id=stud1.academic_year_id,
    )
    db.session.add(stud2)
    db.session.commit()

    # Student 1 has 24/30 (80.0%), Student 2 has AU (percentage=None) -> CS501 average must be 80.0
    save_assessment_marks(
        ia1.id,
        {stud1.id: (24.0, "Numeric"), stud2.id: (0.0, "Audit", "AU")},
        admin.id,
    )

    login_as(client, "admin@test.edu", "AdminPass123!")
    resp = client.get("/analytics/")
    assert resp.status_code == 200
    assert b'labels: ["CS501"]' in resp.data
    assert b"data: [80.0]" in resp.data


def test_faculty_performance_and_student_marks_display_na_for_special_status_only(client):
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    ia1 = Assessment.query.filter_by(name="IA-1").first()
    admin = User.query.filter_by(email="admin@test.edu").first()
    stud_role = Role.query.filter_by(name="student").first()

    # Add second student in same dept/sem/section with ONLY special-status marks (AB)
    u2 = User(email="student_na@test.edu", full_name="Student SpecialOnly", role_id=stud_role.id, is_active=True)
    u2.set_password("StudentPass123!")
    db.session.add(u2)
    db.session.flush()
    stud2 = StudentProfile(
        user_id=u2.id,
        roll_number="CSE003",
        department_id=stud1.department_id,
        semester_id=stud1.semester_id,
        section_id=stud1.section_id,
        academic_year_id=stud1.academic_year_id,
    )
    # Add second subject (CS502) where stud1 has ONLY IC marks (percentage=None)
    cs502 = Subject(
        code="CS502",
        name="Incomplete Subject",
        department_id=stud1.department_id,
        semester_id=stud1.semester_id,
        credits=3,
    )
    db.session.add_all([stud2, cs502])
    db.session.flush()

    cs502_ia1 = Assessment(
        name="CS502 IA-1",
        assessment_type_id=ia1.assessment_type_id,
        subject_id=cs502.id,
        semester_id=stud1.semester_id,
        academic_year_id=ia1.academic_year_id,
        max_marks=30.0,
        passing_marks=12.0,
        created_by=admin.id,
    )
    db.session.add(cs502_ia1)
    db.session.commit()

    # stud1: 24/30 (80.0%) in CS501, IC-only in CS502; stud2: AB-only in CS501
    save_assessment_marks(
        ia1.id,
        {stud1.id: (24.0, "Numeric"), stud2.id: (0.0, "Absent", "AB")},
        admin.id,
    )
    save_assessment_marks(
        cs502_ia1.id,
        {stud1.id: (0.0, "Incomplete", "IC")},
        admin.id,
    )

    # 1. Faculty performance page: preserves 80.0% for stud1 and displays N/A (not None%) for stud2
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    fac_resp = client.get("/faculty/performance")
    assert fac_resp.status_code == 200
    assert b"None%" not in fac_resp.data
    assert b"80.0%" in fac_resp.data
    assert b"N/A" in fac_resp.data
    client.get("/logout", follow_redirects=True)

    # 2. Student marks page (mixed numeric CS501 + IC-only CS502): preserves 80.0%, displays N/A, never None%
    login_as(client, "student1@test.edu", "StudentPass123!")
    stud1_resp = client.get("/marks/student")
    assert stud1_resp.status_code == 200
    assert b"None%" not in stud1_resp.data
    assert b"80.0%" in stud1_resp.data
    assert b"N/A" in stud1_resp.data
    client.get("/logout", follow_redirects=True)

    # 3. Student marks page with ONLY special-status marks across all assessments
    login_as(client, "student_na@test.edu", "StudentPass123!")
    stud2_resp = client.get("/marks/student")
    assert stud2_resp.status_code == 200
    assert b"None%" not in stud2_resp.data
    assert b"N/A" in stud2_resp.data
