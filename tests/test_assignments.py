import io
from datetime import datetime, timedelta, timezone
from database.models import Assignment, AssignmentSubmission, StudyMaterial, Subject
from tests.conftest import login_as


def test_assignment_creation_submission_deadline_and_evaluation(client):
    cs501 = Subject.query.filter_by(code="CS501").first()

    # Faculty creates two assignments: one open, one past deadline without allow_late
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    future_due = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
    past_due = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")

    client.post(
        "/assignments/faculty",
        data={
            "title": "UML Diagram Assignment",
            "subject_id": cs501.id,
            "due_date": future_due,
            "max_marks": "20",
            "description": "Draw class and sequence diagrams.",
        },
        follow_redirects=True,
    )
    client.post(
        "/assignments/faculty",
        data={
            "title": "Expired Assignment",
            "subject_id": cs501.id,
            "due_date": past_due,
            "max_marks": "10",
            "description": "Closed assignment.",
        },
        follow_redirects=True,
    )
    client.get("/logout", follow_redirects=True)

    open_assign = Assignment.query.filter_by(title="UML Diagram Assignment").first()
    closed_assign = Assignment.query.filter_by(title="Expired Assignment").first()
    assert open_assign is not None and closed_assign is not None

    # Student attempts late submission on closed assignment -> rejected
    login_as(client, "student1@test.edu", "StudentPass123!")
    resp_late = client.post(
        "/assignments/student",
        data={"assignment_id": closed_assign.id, "submission_text": "Late answer"},
        follow_redirects=True,
    )
    assert b"deadline has passed" in resp_late.data

    # Student tries invalid file extension (.exe) -> rejected
    resp_bad_ext = client.post(
        "/assignments/student",
        data={
            "assignment_id": open_assign.id,
            "submission_file": (io.BytesIO(b"MZ..."), "malware.exe"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Unsupported file format" in resp_bad_ext.data

    # Student submits valid PDF + text on open assignment
    resp_ok = client.post(
        "/assignments/student",
        data={
            "assignment_id": open_assign.id,
            "submission_text": "Attached UML diagrams PDF.",
            "submission_file": (io.BytesIO(b"%PDF-1.4 sample content"), "uml.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Assignment submitted successfully" in resp_ok.data
    sub = AssignmentSubmission.query.filter_by(assignment_id=open_assign.id).first()
    assert sub is not None
    client.get("/logout", follow_redirects=True)

    # Other student (ECE) cannot download CSE student's submission -> 403
    login_as(client, "student2@test.edu", "StudentPass123!")
    assert client.get(f"/assignments/download/submission/{sub.id}").status_code == 403
    client.get("/logout", follow_redirects=True)

    # Faculty evaluates submission (first invalid marks > max, then valid marks)
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    resp_bad_marks = client.post(
        f"/assignments/faculty/{open_assign.id}/submissions",
        data={"submission_id": sub.id, "marks_awarded": "25", "feedback": "Too high"},
        follow_redirects=True,
    )
    assert b"must be between 0 and 20" in resp_bad_marks.data

    resp_eval = client.post(
        f"/assignments/faculty/{open_assign.id}/submissions",
        data={"submission_id": sub.id, "marks_awarded": "18", "feedback": "Well structured."},
        follow_redirects=True,
    )
    assert b"Submission evaluated successfully" in resp_eval.data
    dl_resp = client.get(f"/assignments/download/submission/{sub.id}")
    assert dl_resp.status_code == 200
    assert dl_resp.data == b"%PDF-1.4 sample content"


def test_study_material_upload_and_department_access(client):
    cs501 = Subject.query.filter_by(code="CS501").first()
    login_as(client, "faculty@test.edu", "FacultyPass123!")

    resp = client.post(
        "/materials/faculty",
        data={
            "title": "Software Architecture Notes",
            "subject_id": cs501.id,
            "material_type": "file",
            "description": "Unit 1 PDF slides",
            "material_file": (io.BytesIO(b"%PDF-1.4 notes"), "arch_notes.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Study material published successfully" in resp.data
    mat = StudyMaterial.query.filter_by(title="Software Architecture Notes").first()
    assert mat is not None
    client.get("/logout", follow_redirects=True)

    # CSE student can view and download
    login_as(client, "student1@test.edu", "StudentPass123!")
    assert b"Software Architecture Notes" in client.get("/materials/student").data
    assert client.get(f"/materials/download/{mat.id}").status_code == 200
    client.get("/logout", follow_redirects=True)

    # ECE student cannot download CSE material -> 403
    login_as(client, "student2@test.edu", "StudentPass123!")
    assert client.get(f"/materials/download/{mat.id}").status_code == 403
    client.get("/logout", follow_redirects=True)

    # Faculty creates external link material, edits it, and validates URL
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    client.post(
        "/materials/faculty",
        data={
            "title": "Video Lecture",
            "subject_id": cs501.id,
            "material_type": "link",
            "external_url": "https://example.org/lecture1",
        },
        follow_redirects=True,
    )
    link_mat = StudyMaterial.query.filter_by(title="Video Lecture").first()
    assert link_mat is not None

    bad_edit = client.post(
        f"/materials/faculty/{link_mat.id}/edit",
        data={"title": "Video Lecture Updated", "external_url": "javascript:alert(1)"},
        follow_redirects=True,
    )
    assert b"valid http:// or https:// URL" in bad_edit.data

    good_edit = client.post(
        f"/materials/faculty/{link_mat.id}/edit",
        data={"title": "Video Lecture Updated", "external_url": "https://example.org/lecture2"},
        follow_redirects=True,
    )
    assert b"Study material updated" in good_edit.data
    assert StudyMaterial.query.filter_by(id=link_mat.id).first().external_url == "https://example.org/lecture2"
