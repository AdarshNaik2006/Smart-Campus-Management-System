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


def test_logged_out_root_and_admin_login_entry(client):
    root = client.get("/", follow_redirects=True)
    assert root.status_code == 200
    assert b'name="email"' in root.data
    assert b'name="password"' in root.data
    assert b'href="/admin/login"' in root.data

    admin_login = client.get("/admin/login")
    assert admin_login.status_code == 200
    assert b"Admin Login" in admin_login.data
    assert b'name="email"' in admin_login.data
    assert b'name="password"' in admin_login.data
    assert b'data-password-toggle="password"' in admin_login.data
    assert b'action="/admin/login"' in admin_login.data

    admin = client.post(
        "/admin/login",
        data={"email": "admin@test.edu", "password": "AdminPass123!"},
        follow_redirects=True,
    )
    assert admin.status_code == 200
    assert b"Admin Dashboard" in admin.data


def test_admin_login_switches_non_admin_session_and_rejects_non_admin_role(client):
    login_as(client, "student1@test.edu", "StudentPass123!")

    admin_login = client.get("/admin/login")
    assert admin_login.status_code == 200
    assert b"Admin Login" in admin_login.data
    assert b"You have been signed out" in admin_login.data

    rejected = client.post(
        "/admin/login",
        data={"email": "student1@test.edu", "password": "StudentPass123!"},
    )
    assert rejected.status_code == 403
    assert b"This sign-in is for Administrator accounts" in rejected.data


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
