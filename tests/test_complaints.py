from database.models import Complaint, Notification, User
from tests.conftest import login_as


def test_complete_complaint_workflow(client):
    # Student submits complaint
    login_as(client, "student1@test.edu", "StudentPass123!")
    resp = client.post(
        "/complaints/student",
        data={
            "category": "Infrastructure",
            "subject_title": "Projector not working in Room 301",
            "description": "The HDMI port on the classroom projector is faulty.",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"tracking ID CMP-" in resp.data
    comp = Complaint.query.filter_by(subject_title="Projector not working in Room 301").first()
    assert comp is not None
    assert comp.status == "Submitted"
    client.get("/logout", follow_redirects=True)

    # Admin assigns complaint to Faculty
    login_as(client, "admin@test.edu", "AdminPass123!")
    fac_user = User.query.filter_by(email="faculty@test.edu").first()
    assign_resp = client.post(
        "/complaints/manage",
        data={
            "complaint_id": comp.id,
            "assigned_to_user_id": fac_user.id,
            "status": "Assigned",
            "comment": "Assigned to lab coordinator Prof. Alan for inspection.",
        },
        follow_redirects=True,
    )
    assert assign_resp.status_code == 200
    assert b"Assigned to lab coordinator Prof. Alan for inspection." in assign_resp.data
    client.get("/logout", follow_redirects=True)

    # Assigned Faculty resolves complaint
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    resolve_resp = client.post(
        "/complaints/manage",
        data={
            "complaint_id": comp.id,
            "status": "Resolved",
            "comment": "Replaced faulty HDMI cable and verified projector output.",
        },
        follow_redirects=True,
    )
    assert resolve_resp.status_code == 200
    assert b"Replaced faulty HDMI cable and verified projector output." in resolve_resp.data
    client.get("/logout", follow_redirects=True)

    # Student tracks resolved complaint & response history
    login_as(client, "student1@test.edu", "StudentPass123!")
    stud_resp = client.get("/complaints/student")
    assert b"Resolved" in stud_resp.data
    assert b"Replaced faulty HDMI cable" in stud_resp.data

    # Student received complaint notifications
    notifs = Notification.query.filter_by(user_id=comp.student.user_id, category="complaint").all()
    assert len(notifs) >= 2

    # Invalid complaint category rejected
    bad_cat = client.post(
        "/complaints/student",
        data={"category": "InvalidCat", "subject_title": "Test", "description": "Desc"},
        follow_redirects=True,
    )
    assert b"Valid category, title, and description are required" in bad_cat.data
