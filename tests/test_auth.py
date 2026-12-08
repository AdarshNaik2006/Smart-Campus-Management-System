from tests.conftest import login_as


def test_role_logins_and_logout(client):
    # Admin login
    resp = login_as(client, "admin@test.edu", "AdminPass123!")
    assert resp.status_code == 200
    assert b"Admin Dashboard" in resp.data
    client.get("/logout", follow_redirects=True)

    # Faculty login
    resp = login_as(client, "faculty@test.edu", "FacultyPass123!")
    assert resp.status_code == 200
    assert b"Assigned Classes" in resp.data
    client.get("/logout", follow_redirects=True)

    # Student login
    resp = login_as(client, "student1@test.edu", "StudentPass123!")
    assert resp.status_code == 200
    assert b"Overall Attendance" in resp.data
    resp_out = client.get("/logout", follow_redirects=True)
    assert b"signed out securely" in resp_out.data


def test_invalid_login_and_no_self_registration(client):
    resp = client.post("/login", data={"email": "admin@test.edu", "password": "wrongpassword"})
    assert resp.status_code == 401
    assert b"Invalid email or password" in resp.data

    # Ensure there is no self-registration endpoint
    reg_resp = client.get("/register")
    assert reg_resp.status_code == 404


def test_password_change_flow(client):
    login_as(client, "student1@test.edu", "StudentPass123!")
    resp = client.post(
        "/change-password",
        data={
            "current_password": "StudentPass123!",
            "new_password": "NewStudentPass99!",
            "confirm_password": "NewStudentPass99!",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Password updated successfully" in resp.data

    client.get("/logout", follow_redirects=True)
    resp2 = login_as(client, "student1@test.edu", "NewStudentPass99!")
    assert b"Overall Attendance" in resp2.data


def test_deactivated_user_blocked_from_login(client):
    login_as(client, "admin@test.edu", "AdminPass123!")
    from database.models import User
    stud = User.query.filter_by(email="student2@test.edu").first()
    client.post(f"/admin/users/{stud.id}/toggle-status", follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    resp = client.post("/login", data={"email": "student2@test.edu", "password": "StudentPass123!"})
    assert resp.status_code == 403
    assert b"deactivated" in resp.data
