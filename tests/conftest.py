import os
import tempfile
import pytest

from app import create_app
from config import TestConfig
from database.db import db
from database.init_db import seed_reference_data
from database.models import (
    AcademicYear,
    Assessment,
    AssessmentType,
    Department,
    FacultyProfile,
    FacultySubjectAssignment,
    Role,
    Section,
    Semester,
    StudentProfile,
    Subject,
    User,
)
from datetime import date


@pytest.fixture()
def app():
    upload_dir = tempfile.mkdtemp(prefix="scms_test_uploads_")

    class LocalTestConfig(TestConfig):
        UPLOAD_FOLDER = upload_dir

    app = create_app(LocalTestConfig)

    with app.app_context():
        db.create_all()
        seed_reference_data()

        # Seed test departments, academic year, subjects, and users
        cse = Department(code="CSE", name="Computer Science and Engineering")
        ece = Department(code="ECE", name="Electronics and Communication Engineering")
        db.session.add_all([cse, ece])
        db.session.flush()

        ay = AcademicYear(name="2026-2027", start_date=date(2026, 8, 1), end_date=date(2027, 5, 31), is_current=True)
        db.session.add(ay)
        db.session.flush()

        sem5 = Semester.query.filter_by(number=5).first()
        sem3 = Semester.query.filter_by(number=3).first()
        sec_a = Section.query.filter_by(name="A").first()
        sec_b = Section.query.filter_by(name="B").first()

        subj_cse = Subject(code="CS501", name="Software Engineering", department_id=cse.id, semester_id=sem5.id, credits=4)
        subj_ece = Subject(code="EC301", name="Signals and Systems", department_id=ece.id, semester_id=sem3.id, credits=4)
        db.session.add_all([subj_cse, subj_ece])
        db.session.flush()

        admin_role = Role.query.filter_by(name="admin").first()
        fac_role = Role.query.filter_by(name="faculty").first()
        stud_role = Role.query.filter_by(name="student").first()

        admin_user = User(email="admin@test.edu", full_name="Test Admin", role_id=admin_role.id, is_active=True)
        admin_user.set_password("AdminPass123!")

        fac_user = User(email="faculty@test.edu", full_name="Prof. Alan", role_id=fac_role.id, is_active=True)
        fac_user.set_password("FacultyPass123!")

        stud1_user = User(email="student1@test.edu", full_name="Student One", role_id=stud_role.id, is_active=True)
        stud1_user.set_password("StudentPass123!")

        stud2_user = User(email="student2@test.edu", full_name="Student Two", role_id=stud_role.id, is_active=True)
        stud2_user.set_password("StudentPass123!")

        db.session.add_all([admin_user, fac_user, stud1_user, stud2_user])
        db.session.flush()

        fac_prof = FacultyProfile(user_id=fac_user.id, employee_id="FAC001", department_id=cse.id, designation="Associate Professor")
        stud1_prof = StudentProfile(user_id=stud1_user.id, roll_number="CSE001", department_id=cse.id, semester_id=sem5.id, section_id=sec_a.id, academic_year_id=ay.id)
        stud2_prof = StudentProfile(user_id=stud2_user.id, roll_number="ECE001", department_id=ece.id, semester_id=sem3.id, section_id=sec_b.id, academic_year_id=ay.id)
        db.session.add_all([fac_prof, stud1_prof, stud2_prof])
        db.session.flush()

        db.session.add(
            FacultySubjectAssignment(
                faculty_id=fac_prof.id,
                subject_id=subj_cse.id,
                department_id=cse.id,
                semester_id=sem5.id,
                section_id=sec_a.id,
                academic_year_id=ay.id,
                is_active=True,
            )
        )

        ia_type = AssessmentType.query.filter_by(name="Internal Assessment").first()
        db.session.add(
            Assessment(
                name="IA-1",
                assessment_type_id=ia_type.id,
                subject_id=subj_cse.id,
                semester_id=sem5.id,
                academic_year_id=ay.id,
                max_marks=30.0,
                passing_marks=12.0,
                created_by=admin_user.id,
            )
        )
        db.session.commit()

        yield app

        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def login_as(client, email, password):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=True)
