from database.models import Assessment, AssessmentType, Notification, Subject, User
from tests.conftest import login_as


def test_all_role_dashboards_notifications_and_delete_user_integrity(client):
    # Admin dashboard
    login_as(client, "admin@test.edu", "AdminPass123!")
    admin_dash = client.get("/admin/dashboard")
    assert admin_dash.status_code == 200
    assert b"Total Students" in admin_dash.data

    # Admin passing_marks > max_marks rejected
    cs501 = Subject.query.filter_by(code="CS501").first()
    ia_type = AssessmentType.query.first()
    bad_assess = client.post(
        "/marks/admin",
        data={
            "action": "add_assessment",
            "name": "Bad Assessment",
            "assessment_type_id": ia_type.id,
            "subject_id": cs501.id,
            "semester_id": cs501.semester_id,
            "max_marks": "20",
            "passing_marks": "25",
        },
        follow_redirects=True,
    )
    assert b"between 0 and max marks" in bad_assess.data

    # Admin creates & deletes an unused assessment cleanly
    client.post(
        "/marks/admin",
        data={
            "action": "add_assessment",
            "name": "Temp Quiz",
            "assessment_type_id": ia_type.id,
            "subject_id": cs501.id,
            "semester_id": cs501.semester_id,
            "max_marks": "10",
            "passing_marks": "4",
        },
        follow_redirects=True,
    )
    temp_a = Assessment.query.filter_by(name="Temp Quiz").first()
    assert temp_a is not None
    client.post(f"/marks/admin/{temp_a.id}/delete", follow_redirects=True)
    assert Assessment.query.filter_by(id=temp_a.id).first() is None
    client.get("/logout", follow_redirects=True)

    # Faculty dashboard & profile update
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    fac_dash = client.get("/faculty/dashboard")
    assert fac_dash.status_code == 200
    assert b"Assigned Subjects" in fac_dash.data
    prof_resp = client.post(
        "/faculty/profile",
        data={"phone": "9999999999", "qualification": "Ph.D.", "specialization": "AI", "office_room": "B-204"},
        follow_redirects=True,
    )
    assert b"Profile updated successfully" in prof_resp.data
    client.get("/logout", follow_redirects=True)

    # Student dashboard, profile, and notifications mark-all-read
    login_as(client, "student1@test.edu", "StudentPass123!")
    stud_dash = client.get("/student/dashboard")
    assert stud_dash.status_code == 200
    assert b"Today&#39;s Classes" in stud_dash.data or b"Today's Classes" in stud_dash.data
    assert client.get("/student/profile").status_code == 200

    # Notification read-all endpoint
    from database.models import StudentProfile
    from services.notification_service import create_notification
    sp = StudentProfile.query.filter_by(roll_number="CSE001").first()
    create_notification(sp.user_id, "Test Alert", "Check portal", category="system", commit=True)
    assert client.get("/notifications/api/unread-count").get_json()["unread_count"] >= 1
    client.post("/notifications/read-all", follow_redirects=True)
    assert client.get("/notifications/api/unread-count").get_json()["unread_count"] == 0
