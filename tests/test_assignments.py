import io
import os
from datetime import datetime, timedelta, timezone
import pytest
from database.models import Assignment, AssignmentSubmission, Notification, StudyMaterial, Subject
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


@pytest.mark.parametrize("bad_max", ["nan", "inf", "-inf", "0", "-5", "abc"])
def test_assignment_creation_rejects_invalid_and_non_finite_max_marks(client, bad_max):
    cs501 = Subject.query.filter_by(code="CS501").first()
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    due_str = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")

    before_count = Assignment.query.count()
    resp = client.post(
        "/assignments/faculty",
        data={
            "title": f"Bad Max {bad_max}",
            "subject_id": cs501.id,
            "due_date": due_str,
            "max_marks": bad_max,
            "description": "Validation check.",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert Assignment.query.filter_by(title=f"Bad Max {bad_max}").first() is None
    assert Assignment.query.count() == before_count


def test_assignment_evaluation_boundaries_and_non_finite_rejection(client):
    cs501 = Subject.query.filter_by(code="CS501").first()
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    due_str = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")

    # Normal creation with fractional positive boundary max_marks = 0.5 and standard 20
    resp_small = client.post(
        "/assignments/faculty",
        data={
            "title": "Boundary Small Max",
            "subject_id": cs501.id,
            "due_date": due_str,
            "max_marks": "0.5",
            "description": "Minimum positive fractional max marks.",
        },
        follow_redirects=True,
    )
    assert b"Assignment created" in resp_small.data
    assert Assignment.query.filter_by(title="Boundary Small Max").first().max_marks == 0.5

    client.post(
        "/assignments/faculty",
        data={
            "title": "Boundary Eval Test",
            "subject_id": cs501.id,
            "due_date": due_str,
            "max_marks": "20",
            "description": "Eval validation.",
        },
        follow_redirects=True,
    )
    assign = Assignment.query.filter_by(title="Boundary Eval Test").first()
    client.get("/logout", follow_redirects=True)

    login_as(client, "student1@test.edu", "StudentPass123!")
    client.post(
        "/assignments/student",
        data={"assignment_id": assign.id, "submission_text": "Submitted work"},
        follow_redirects=True,
    )
    client.get("/logout", follow_redirects=True)
    sub = AssignmentSubmission.query.filter_by(assignment_id=assign.id).first()

    login_as(client, "faculty@test.edu", "FacultyPass123!")
    notif_before = Notification.query.filter_by(user_id=sub.student.user_id).count()

    # Reject NaN, +inf, -inf, and out-of-range boundaries before touching submission/notifications
    for bad_score in ("nan", "inf", "-inf", "-0.1", "20.1"):
        resp = client.post(
            f"/assignments/faculty/{assign.id}/submissions",
            data={"submission_id": sub.id, "marks_awarded": bad_score, "feedback": "Should not save"},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        refreshed = AssignmentSubmission.query.filter_by(id=sub.id).first()
        assert refreshed.status == "submitted"
        assert refreshed.marks_awarded is None
        assert refreshed.feedback is None
        assert Notification.query.filter_by(user_id=sub.student.user_id).count() == notif_before

    # Accept exact 0 and exact max_marks boundaries
    resp_zero = client.post(
        f"/assignments/faculty/{assign.id}/submissions",
        data={"submission_id": sub.id, "marks_awarded": "0", "feedback": "Zero boundary"},
        follow_redirects=True,
    )
    assert b"Submission evaluated successfully" in resp_zero.data
    assert AssignmentSubmission.query.filter_by(id=sub.id).first().marks_awarded == 0.0

    resp_max = client.post(
        f"/assignments/faculty/{assign.id}/submissions",
        data={"submission_id": sub.id, "marks_awarded": "20", "feedback": "Full boundary"},
        follow_redirects=True,
    )
    assert b"Submission evaluated successfully" in resp_max.data
    refreshed_final = AssignmentSubmission.query.filter_by(id=sub.id).first()
    assert refreshed_final.marks_awarded == 20.0
    assert refreshed_final.feedback == "Full boundary"


def test_evaluated_assignment_resubmission_rejected_before_saving_file(client, app):
    cs501 = Subject.query.filter_by(code="CS501").first()
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    due_str = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")

    client.post(
        "/assignments/faculty",
        data={
            "title": "Evaluated Orphan File Check",
            "subject_id": cs501.id,
            "due_date": due_str,
            "max_marks": "20",
            "description": "Ensure rejected resubmission leaves no orphaned file.",
        },
        follow_redirects=True,
    )
    assign = Assignment.query.filter_by(title="Evaluated Orphan File Check").first()
    client.get("/logout", follow_redirects=True)

    # Initial submission + faculty evaluation
    login_as(client, "student1@test.edu", "StudentPass123!")
    client.post(
        "/assignments/student",
        data={
            "assignment_id": assign.id,
            "submission_text": "Initial answer",
            "submission_file": (io.BytesIO(b"%PDF-1.4 initial"), "initial.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    client.get("/logout", follow_redirects=True)

    sub = AssignmentSubmission.query.filter_by(assignment_id=assign.id).first()
    orig_file_path = sub.file_path

    login_as(client, "faculty@test.edu", "FacultyPass123!")
    client.post(
        f"/assignments/faculty/{assign.id}/submissions",
        data={"submission_id": sub.id, "marks_awarded": "17", "feedback": "Evaluated"},
        follow_redirects=True,
    )
    client.get("/logout", follow_redirects=True)

    submissions_dir = os.path.join(app.config["UPLOAD_FOLDER"], "submissions")
    files_before = set(os.listdir(submissions_dir))

    # Student attempts resubmission with a valid PDF after evaluation -> must be rejected without saving file
    login_as(client, "student1@test.edu", "StudentPass123!")
    resp_resub = client.post(
        "/assignments/student",
        data={
            "assignment_id": assign.id,
            "submission_text": "Attempted overwrite",
            "submission_file": (io.BytesIO(b"%PDF-1.4 rogue resubmission"), "should_not_persist.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"already been evaluated and cannot be resubmitted" in resp_resub.data

    files_after = set(os.listdir(submissions_dir))
    assert files_after == files_before
    unchanged_sub = AssignmentSubmission.query.filter_by(id=sub.id).first()
    assert unchanged_sub.file_path == orig_file_path
    assert unchanged_sub.submission_text == "Initial answer"
    assert unchanged_sub.marks_awarded == 17.0
