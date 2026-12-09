import io
from docx import Document as DocxDocument
from database.models import Announcement, Department, NoticeRecipient, StudentProfile
from services.notice_analyzer import analyze_notice_text
from tests.conftest import login_as


def test_smart_notice_analyzer_exact_example(app):
    with app.app_context():
        result = analyze_notice_text(
            title="Placement Training Notice",
            content="All 5th semester CSE students must register for placement training before 15 December.",
        )
        assert result["detected_department"] == "CSE"
        assert result["detected_semester"] == 5
        assert result["detected_priority"] == "High Priority"
        assert result["detected_deadline"] == "15 December"
        assert "register" in (result["detected_action"] or "").lower()
        assert "5th semester CSE" in result["target_audience_summary"]
        assert result["confidence_score"] >= 0.7


def test_smart_notice_analyzer_does_not_invent_missing_fields(app):
    with app.app_context():
        result = analyze_notice_text(
            title="Campus Cleanliness Drive",
            content="Volunteers are invited to join the campus cleanliness initiative this weekend.",
        )
        assert result["detected_department"] is None
        assert result["detected_semester"] is None
        assert result["detected_deadline"] is None
        assert result["target_all"] is True


def test_smart_notice_analyzer_short_dept_code_stopwords_and_corrupt_pdf(client, app):
    from database.db import db
    from database.models import Department

    with app.app_context():
        me = Department(code="ME", name="Mechanical Engineering")
        it = Department(code="IT", name="Information Technology")
        db.session.add_all([me, it])
        db.session.commit()

        # Lowercase English words "me" and "it" must NOT falsely match ME or IT departments
        res_general = analyze_notice_text(
            title="Library Reminder",
            content="Please inform me before submitting it to the library desk.",
        )
        assert res_general["detected_department"] is None

        # Uppercase department code "ME" MUST match Mechanical Engineering
        res_me = analyze_notice_text(
            title="Workshop Notice",
            content="All 3rd semester ME students must attend the CAD workshop.",
        )
        assert res_me["detected_department"] == "ME"
        assert res_me["detected_semester"] == 3

    # Corrupted PDF upload must flash a friendly error rather than crashing 500
    login_as(client, "admin@test.edu", "AdminPass123!")
    bad_pdf = client.post(
        "/notices/manage",
        data={
            "title": "Corrupt PDF Test",
            "content": "",
            "attachment": (io.BytesIO(b"not a valid pdf"), "broken.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad_pdf.status_code == 200
    assert b"Could not extract text from PDF" in bad_pdf.data


def test_notice_safety_rule_and_department_distribution_via_docx(client):
    # Create an in-memory DOCX notice
    doc = DocxDocument()
    doc.add_paragraph("All 5th semester CSE students must register for placement training before 15 December.")
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)

    # Faculty uploads DOCX notice -> saved as DRAFT (never auto-published)
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    resp = client.post(
        "/notices/manage",
        data={
            "title": "Placement Drive Registration",
            "content": "",
            "attachment": (buf, "placement_notice.docx"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    ann = Announcement.query.filter_by(title="Placement Drive Registration").first()
    assert ann is not None
    assert ann.status == "draft"
    assert ann.analysis.detected_department == "CSE"
    assert ann.analysis.detected_semester == 5
    client.get("/logout", follow_redirects=True)

    # Student CANNOT see draft notice before Admin approval
    login_as(client, "student1@test.edu", "StudentPass123!")
    assert b"Placement Drive Registration" not in client.get("/notices/feed").data
    client.get("/logout", follow_redirects=True)

    # Admin reviews and approves distribution
    login_as(client, "admin@test.edu", "AdminPass123!")
    cse = Department.query.filter_by(code="CSE").first()
    approve_resp = client.post(
        f"/notices/{ann.id}/review",
        data={
            "title": ann.title,
            "content": ann.content,
            "category": "Placement",
            "priority": "High Priority",
            "is_important": "1",
            "target_department_id": cse.id,
            "target_semester_id": ann.target_semester_id,
            "deadline_date": "2026-12-15",
            "action_required": "Register for placement training",
            "action_mode": "approve",
        },
        follow_redirects=True,
    )
    assert b"approved and distributed" in approve_resp.data
    client.get("/logout", follow_redirects=True)

    # CSE student sees the notice; ECE student does NOT
    login_as(client, "student1@test.edu", "StudentPass123!")
    assert b"Placement Drive Registration" in client.get("/notices/feed").data
    client.get("/logout", follow_redirects=True)

    login_as(client, "student2@test.edu", "StudentPass123!")
    assert b"Placement Drive Registration" not in client.get("/notices/feed").data
    client.get("/logout", follow_redirects=True)

    # Admin can re-analyze, reject malformed date gracefully, and archive notice
    login_as(client, "admin@test.edu", "AdminPass123!")
    bad_date_resp = client.post(
        f"/notices/{ann.id}/review",
        data={"title": ann.title, "content": ann.content, "deadline_date": "not-a-date", "action_mode": "save_draft"},
        follow_redirects=True,
    )
    assert b"Invalid expiry or deadline date" in bad_date_resp.data

    re_resp = client.post(
        f"/notices/{ann.id}/review",
        data={"title": ann.title, "content": "All 5th semester CSE students must submit lab records before 20 December.", "action_mode": "reanalyze"},
        follow_redirects=True,
    )
    assert b"Notice re-analyzed" in re_resp.data

    client.post(f"/notices/{ann.id}/archive", follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    login_as(client, "student1@test.edu", "StudentPass123!")
    assert b"Placement Drive Registration" not in client.get("/notices/feed").data
