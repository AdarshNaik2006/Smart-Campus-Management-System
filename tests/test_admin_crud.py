from database.db import db
from database.models import Department, FacultyProfile, FacultySubjectAssignment, InstitutionSettings, Section, Semester, StudentProfile, Subject, User
from tests.conftest import login_as


def test_admin_user_and_academic_management_workflows(client):
    login_as(client, "admin@test.edu", "AdminPass123!")

    # Configure institution settings (generic name & thresholds)
    resp_set = client.post(
        "/admin/settings",
        data={
            "institution_name": "National Institute of Technology Demo",
            "institution_short_name": "NITD",
            "institution_tagline": "Excellence in Engineering",
            "attendance_threshold": "75",
            "low_marks_threshold": "40",
            "low_subjects_threshold": "2",
        },
        follow_redirects=True,
    )
    assert resp_set.status_code == 200
    assert InstitutionSettings.query.first().institution_short_name == "NITD"

    # Create new department
    resp_dept = client.post(
        "/admin/academics/departments",
        data={"code": "ME", "name": "Mechanical Engineering", "description": "Mech Dept"},
        follow_redirects=True,
    )
    assert resp_dept.status_code == 200
    me_dept = Department.query.filter_by(code="ME").first()
    assert me_dept is not None

    sem1 = Semester.query.filter_by(number=1).first()
    sec_a = Section.query.filter_by(name="A").first()

    # Add subject
    resp_subj = client.post(
        "/admin/academics/subjects",
        data={
            "code": "ME101",
            "name": "Engineering Mechanics",
            "department_id": me_dept.id,
            "semester_id": sem1.id,
            "subject_type": "Theory",
            "credits": "4",
        },
        follow_redirects=True,
    )
    assert resp_subj.status_code == 200
    me101 = Subject.query.filter_by(code="ME101").first()
    assert me101 is not None

    # Create faculty
    resp_fac = client.post(
        "/admin/users/create-faculty",
        data={
            "full_name": "Dr. Priya Nair",
            "email": "priya@test.edu",
            "employee_id": "FAC002",
            "password": "FacultyPass123!",
            "department_id": me_dept.id,
            "designation": "Professor",
        },
        follow_redirects=True,
    )
    assert resp_fac.status_code == 200
    fac2 = FacultyProfile.query.filter_by(employee_id="FAC002").first()
    assert fac2 is not None

    # Create student
    resp_stud = client.post(
        "/admin/users/create-student",
        data={
            "full_name": "Rohan Kumar",
            "email": "rohan@test.edu",
            "roll_number": "ME001",
            "password": "StudentPass123!",
            "department_id": me_dept.id,
            "semester_id": sem1.id,
            "section_id": sec_a.id,
        },
        follow_redirects=True,
    )
    assert resp_stud.status_code == 200
    stud_new = StudentProfile.query.filter_by(roll_number="ME001").first()
    assert stud_new is not None

    # Edit user
    resp_edit = client.post(
        f"/admin/users/{stud_new.user_id}/edit",
        data={
            "full_name": "Rohan K.",
            "email": "rohan@test.edu",
            "roll_number": "ME001",
            "department_id": me_dept.id,
            "semester_id": sem1.id,
            "section_id": sec_a.id,
        },
        follow_redirects=True,
    )
    assert resp_edit.status_code == 200
    assert User.query.filter_by(email="rohan@test.edu").first().full_name == "Rohan K."

    # Assign faculty to ME101
    resp_assign = client.post(
        "/admin/academics/assign-faculty",
        data={
            "faculty_id": fac2.id,
            "subject_id": me101.id,
            "section_id": sec_a.id,
        },
        follow_redirects=True,
    )
    assert resp_assign.status_code == 200
    fsa = FacultySubjectAssignment.query.filter_by(faculty_id=fac2.id, subject_id=me101.id).first()
    assert fsa is not None

    # Verify edit_user preserves academic_year_id & rejects duplicate roll number
    from database.models import AcademicYear
    ay = AcademicYear.query.first()
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    resp_dup_roll = client.post(
        f"/admin/users/{stud_new.user_id}/edit",
        data={
            "full_name": "Rohan K.",
            "email": "rohan@test.edu",
            "roll_number": "CSE001",
            "department_id": me_dept.id,
            "semester_id": sem1.id,
            "section_id": sec_a.id,
        },
        follow_redirects=True,
    )
    assert b"already assigned to another student" in resp_dup_roll.data

    # Editing user with academic_year_id preserves it
    client.post(
        f"/admin/users/{stud1.user_id}/edit",
        data={
            "full_name": stud1.user.full_name,
            "email": stud1.user.email,
            "roll_number": "CSE001",
            "department_id": stud1.department_id,
            "semester_id": stud1.semester_id,
            "section_id": stud1.section_id,
            "academic_year_id": ay.id,
        },
        follow_redirects=True,
    )
    assert StudentProfile.query.filter_by(roll_number="CSE001").first().academic_year_id == ay.id

    # Invalid threshold rejected
    resp_bad_thresh = client.post(
        "/admin/settings",
        data={
            "institution_name": "NITD",
            "institution_short_name": "NITD",
            "attendance_threshold": "150",
            "low_marks_threshold": "40",
            "low_subjects_threshold": "2",
        },
        follow_redirects=True,
    )
    assert b"between 0 and 100" in resp_bad_thresh.data

    # Delete faculty assignment works
    resp_del_fsa = client.post(f"/admin/academics/assign-faculty/{fsa.id}/delete", follow_redirects=True)
    assert resp_del_fsa.status_code == 200
    assert FacultySubjectAssignment.query.filter_by(id=fsa.id).first() is None


def test_user_management_explains_when_no_active_departments(client):
    login_as(client, "admin@test.edu", "AdminPass123!")
    for department in Department.query.all():
        department.is_active = False
    db.session.commit()

    response = client.get("/admin/users")

    assert response.status_code == 200
    assert b"No active departments are configured" in response.data
    assert b'href="/admin/academics"' in response.data
    assert b'data-bs-target="#addStudentModal" disabled' in response.data
    assert b'data-bs-target="#addFacultyModal" disabled' in response.data


def test_user_management_department_filter_lists_active_departments(client):
    login_as(client, "admin@test.edu", "AdminPass123!")

    response = client.get("/admin/users")

    assert response.status_code == 200
    assert b'<select name="department_id"' in response.data
    assert b">CSE</option>" in response.data
    assert b">ADE</option>" in response.data
    assert b">EC</option>" in response.data
    assert b">EEE</option>" in response.data
    assert b">CV</option>" in response.data
