from tests.conftest import login_as


def test_unauthenticated_redirects_to_login(client):
    for path in ["/admin/dashboard", "/faculty/dashboard", "/student/dashboard", "/notices/feed"]:
        resp = client.get(path)
        assert resp.status_code == 302
        assert "/login" in resp.location


def test_role_based_access_control(client):
    # Student cannot access Admin or Faculty routes
    login_as(client, "student1@test.edu", "StudentPass123!")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/admin/users").status_code == 403
    assert client.get("/faculty/dashboard").status_code == 403
    assert client.get("/attendance/faculty").status_code == 403
    assert client.get("/marks/faculty").status_code == 403
    assert client.get("/analytics/").status_code == 403
    client.get("/logout", follow_redirects=True)

    # Faculty cannot access Admin or Student routes
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/admin/academics").status_code == 403
    assert client.get("/student/dashboard").status_code == 403
    client.get("/logout", follow_redirects=True)


def test_faculty_cannot_access_unassigned_subject_attendance_or_marks(client):
    from database.models import Department, Section, Semester, Subject
    ece = Department.query.filter_by(code="ECE").first()
    sem3 = Semester.query.filter_by(number=3).first()
    sec_b = Section.query.filter_by(name="B").first()
    ec301 = Subject.query.filter_by(code="EC301").first()

    login_as(client, "faculty@test.edu", "FacultyPass123!")
    resp = client.post(
        "/attendance/faculty",
        data={
            "department_id": ece.id,
            "semester_id": sem3.id,
            "section_id": sec_b.id,
            "subject_id": ec301.id,
            "session_date": "2026-12-01",
            "allow_update": "0",
        },
        follow_redirects=True,
    )
    assert b"not authorized" in resp.data


def test_mid_session_deactivation_and_logo_traversal_and_open_redirect(client):
    import os
    from database.db import db
    from database.models import User

    # Open redirect backslash check
    redir_resp = client.post(
        "/login?next=/\\evil.com",
        data={"email": "student2@test.edu", "password": "StudentPass123!"},
        follow_redirects=False,
    )
    assert redir_resp.status_code == 302
    assert "evil.com" not in redir_resp.location

    # Mid-session deactivation blocks @login_required-only routes too
    stud2 = User.query.filter_by(email="student2@test.edu").first()
    stud2.is_active = False
    db.session.commit()
    blocked_resp = client.get("/notifications/", follow_redirects=False)
    assert blocked_resp.status_code == 302
    assert "/login" in blocked_resp.location

    # Path traversal out of logos/ subfolder into submissions/ must return 404
    sub_dir = os.path.join(client.application.config["UPLOAD_FOLDER"], "submissions")
    os.makedirs(sub_dir, exist_ok=True)
    secret_file = os.path.join(sub_dir, "secret.pdf")
    with open(secret_file, "wb") as f:
        f.write(b"%PDF-1.4 secret")
    assert client.get("/branding/logo/../submissions/secret.pdf").status_code == 404
