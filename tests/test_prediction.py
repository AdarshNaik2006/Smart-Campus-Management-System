from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import os
import re
import pytest

from database.db import db
from database.models import (
    AcademicYear,
    Assessment,
    AssessmentType,
    AttendanceRecord,
    AttendanceSession,
    Department,
    FacultyProfile,
    FacultySubjectAssignment,
    Role,
    Section,
    Semester,
    StudentEnrollment,
    StudentMark,
    StudentProfile,
    Subject,
    User,
)
from ml_experiments.predictor import AcademicPerformancePredictor
from services.prediction_service import (
    PROJECT_ROOT,
    clear_predictor_cache,
    extract_student_subject_features,
    get_predictor,
    get_student_allowed_subjects,
    is_model_artifact_available,
    resolve_model_path,
)
from tests.conftest import login_as


def _seed_attendance_and_vtu_cie(student: StudentProfile, subject: Subject, faculty: FacultyProfile, admin_user: User):
    """Create 5 conducted sessions (4 Present = 80%) + 1 cancelled session and complete VTU regular CIE (40.0/50)."""
    start_day = date(2026, 9, 1)
    for idx in range(5):
        s_date = start_day + timedelta(days=idx)
        sess = AttendanceSession(
            subject_id=subject.id,
            faculty_id=faculty.id,
            department_id=student.department_id,
            semester_id=student.semester_id,
            section_id=student.section_id,
            session_date=s_date,
            is_cancelled=False,
        )
        db.session.add(sess)
        db.session.flush()
        db.session.add(
            AttendanceRecord(
                session_id=sess.id,
                student_id=student.id,
                subject_id=subject.id,
                attendance_date=s_date,
                status="Present" if idx < 4 else "Absent",
                marked_by=faculty.user_id,
            )
        )

    # Cancelled session must not affect attendance percentage
    cancelled_day = start_day + timedelta(days=10)
    cancelled_sess = AttendanceSession(
        subject_id=subject.id,
        faculty_id=faculty.id,
        department_id=student.department_id,
        semester_id=student.semester_id,
        section_id=student.section_id,
        session_date=cancelled_day,
        is_cancelled=True,
    )
    db.session.add(cancelled_sess)

    ia_type = AssessmentType.query.filter_by(name="Internal Assessment").first()
    assign_type = AssessmentType.query.filter_by(name="Assignment").first()
    ay = AcademicYear.query.filter_by(is_current=True).first()

    a_ia1 = Assessment(
        name="VTU IA1",
        assessment_type_id=ia_type.id,
        subject_id=subject.id,
        semester_id=subject.semester_id,
        academic_year_id=ay.id if ay else None,
        max_marks=25.0,
        passing_marks=10.0,
        vtu_component="ia1",
        created_by=admin_user.id,
    )
    a_ia2 = Assessment(
        name="VTU IA2",
        assessment_type_id=ia_type.id,
        subject_id=subject.id,
        semester_id=subject.semester_id,
        academic_year_id=ay.id if ay else None,
        max_marks=25.0,
        passing_marks=10.0,
        vtu_component="ia2",
        created_by=admin_user.id,
    )
    a_cca = Assessment(
        name="VTU CCA",
        assessment_type_id=assign_type.id,
        subject_id=subject.id,
        semester_id=subject.semester_id,
        academic_year_id=ay.id if ay else None,
        max_marks=25.0,
        passing_marks=10.0,
        vtu_component="cca",
        created_by=admin_user.id,
    )
    db.session.add_all([a_ia1, a_ia2, a_cca])
    db.session.flush()

    # IA1=20, IA2=22 -> IAT=21.0; CCA=19.0 -> Total CIE = 40.0 / 50
    db.session.add_all([
        StudentMark(assessment_id=a_ia1.id, student_id=student.id, marks_obtained=20.0, entered_by=faculty.user_id),
        StudentMark(assessment_id=a_ia2.id, student_id=student.id, marks_obtained=22.0, entered_by=faculty.user_id),
        StudentMark(assessment_id=a_cca.id, student_id=student.id, marks_obtained=19.0, entered_by=faculty.user_id),
    ])
    db.session.commit()


def test_prediction_unauthenticated_and_role_permissions(client):
    assert client.get("/prediction/student", follow_redirects=False).status_code == 302
    assert client.get("/prediction/faculty", follow_redirects=False).status_code == 302

    # Admin must remain excluded from prediction routes and sidebar
    login_as(client, "admin@test.edu", "AdminPass123!")
    assert client.get("/prediction/student").status_code == 403
    assert client.get("/prediction/faculty").status_code == 403
    admin_dash = client.get("/admin/dashboard")
    assert admin_dash.status_code == 200
    assert b"/prediction/" not in admin_dash.data
    client.get("/logout", follow_redirects=True)

    # Student can access student predictor only (403 on faculty predictor)
    login_as(client, "student1@test.edu", "StudentPass123!")
    stud_resp = client.get("/prediction/student")
    assert stud_resp.status_code == 200
    assert b"SEE Predictor (Experimental)" in stud_resp.data
    assert client.get("/prediction/faculty").status_code == 403
    client.get("/logout", follow_redirects=True)

    # Faculty can access faculty predictor only (403 on student predictor)
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    fac_resp = client.get("/prediction/faculty")
    assert fac_resp.status_code == 200
    assert b"SEE Predictor (Experimental)" in fac_resp.data
    assert client.get("/prediction/student").status_code == 403
    client.get("/logout", follow_redirects=True)


def test_prediction_id_tampering_and_unauthorized_access(client):
    ec301 = Subject.query.filter_by(code="EC301").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    stud2 = StudentProfile.query.filter_by(roll_number="EC001").first()
    ec = Department.query.filter_by(code="EC").first()
    sem3 = Semester.query.filter_by(number=3).first()
    sec_b = Section.query.filter_by(name="B").first()
    fac_role = Role.query.filter_by(name="faculty").first()

    # Student 1 (CSE Sem 5) cannot inspect or submit EC301 (EC Sem 3) or invalid subject IDs
    login_as(client, "student1@test.edu", "StudentPass123!")
    assert client.get(f"/prediction/student?subject_id={ec301.id}").status_code == 403
    assert client.get("/prediction/student?subject_id=notanint").status_code == 403
    assert client.get("/prediction/student?subject_id=999999").status_code == 403
    assert client.post(
        "/prediction/student",
        data={
            "subject_id": ec301.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "85",
            "Total_CIE_Marks": "40",
        },
    ).status_code == 403
    client.get("/logout", follow_redirects=True)

    # Create second faculty assigned only to EC301 (Sem 3 Sec B)
    u2 = User(email="fac_ec@test.edu", full_name="Prof. Grace", role_id=fac_role.id, is_active=True)
    u2.set_password("FacultyPass123!")
    db.session.add(u2)
    db.session.flush()
    fac2 = FacultyProfile(user_id=u2.id, employee_id="FAC002", department_id=ec.id)
    db.session.add(fac2)
    db.session.flush()
    assign2 = FacultySubjectAssignment(
        faculty_id=fac2.id,
        subject_id=ec301.id,
        department_id=ec.id,
        semester_id=sem3.id,
        section_id=sec_b.id,
        is_active=True,
    )
    db.session.add(assign2)
    db.session.commit()

    fac1_assign = FacultySubjectAssignment.query.filter_by(subject_id=cs501.id).first()

    # FAC001 cannot use FAC002's assignment_id, cannot query EC001, and cannot override subject_id in POST
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    assert client.get(f"/prediction/faculty?assignment_id={assign2.id}").status_code == 403
    assert client.get(f"/prediction/faculty?assignment_id={fac1_assign.id}&student_id={stud2.id}").status_code == 403
    assert client.post(
        "/prediction/faculty",
        data={
            "assignment_id": fac1_assign.id,
            "student_id": stud2.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "85",
            "Total_CIE_Marks": "40",
        },
    ).status_code == 403
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    assert client.post(
        "/prediction/faculty",
        data={
            "assignment_id": fac1_assign.id,
            "student_id": stud1.id,
            "subject_id": ec301.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "85",
            "Total_CIE_Marks": "40",
        },
    ).status_code == 403
    client.get("/logout", follow_redirects=True)


def test_prediction_database_autofill_and_manual_inputs(client):
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    stud2 = StudentProfile.query.filter_by(roll_number="EC001").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    ec301 = Subject.query.filter_by(code="EC301").first()
    fac1 = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    admin_user = User.query.filter_by(email="admin@test.edu").first()

    _seed_attendance_and_vtu_cie(stud1, cs501, fac1, admin_user)

    # CSE001 + CS501 has DB Attendance (80.0), VTU CIE (40.0), Subject Credits (4), and manual CGPA/Backlogs
    extracted_cse = extract_student_subject_features(stud1, cs501)
    assert extracted_cse["fields"]["Attendance_Percentage"]["available_in_db"] is True
    assert extracted_cse["fields"]["Attendance_Percentage"]["value"] == 80.0
    assert extracted_cse["fields"]["Total_CIE_Marks"]["available_in_db"] is True
    assert extracted_cse["fields"]["Total_CIE_Marks"]["value"] == 40.0
    assert extracted_cse["fields"]["Subject_Credits"]["available_in_db"] is True
    assert extracted_cse["fields"]["Subject_Credits"]["value"] == 4
    assert extracted_cse["fields"]["Previous_CGPA"]["available_in_db"] is False
    assert extracted_cse["fields"]["Backlog_Count"]["available_in_db"] is False

    # EC001 + EC301 has no attendance/CIE yet -> those become Manual Input Required
    extracted_ec = extract_student_subject_features(stud2, ec301)
    assert extracted_ec["fields"]["Attendance_Percentage"]["available_in_db"] is False
    assert extracted_ec["fields"]["Total_CIE_Marks"]["available_in_db"] is False
    assert extracted_ec["fields"]["Subject_Credits"]["available_in_db"] is True

    # Non-credit (0 credits) subject flagged as unsupported by 1-4 credit model
    cse_dept = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    nc_subj = Subject(
        code="CS509",
        name="NSS Non-Credit",
        department_id=cse_dept.id,
        semester_id=sem5.id,
        credits=0,
        subject_type="Theory",
        evaluation_scheme="non_credit",
        see_required=False,
    )
    db.session.add(nc_subj)
    db.session.commit()
    extracted_nc = extract_student_subject_features(stud1, nc_subj)
    assert extracted_nc["credits_supported"] is False

    login_as(client, "student1@test.edu", "StudentPass123!")
    resp = client.get(f"/prediction/student?subject_id={cs501.id}")
    assert resp.status_code == 200
    assert b"Loaded from Database" in resp.data
    assert b"Manual Input Required" in resp.data
    assert b'value="80.0"' in resp.data
    assert b'value="40.0"' in resp.data
    assert b'value="4"' in resp.data


@pytest.mark.parametrize("bad_num", ["nan", "inf", "-inf", "abc"])
def test_prediction_validation_rejects_non_finite_and_preserves_inputs(client, bad_num):
    cs501 = Subject.query.filter_by(code="CS501").first()
    login_as(client, "student1@test.edu", "StudentPass123!")

    # Invalid Previous_CGPA alongside valid manual Backlog_Count=2 -> rejects & preserves Backlog_Count
    resp = client.post(
        "/prediction/student",
        data={
            "subject_id": cs501.id,
            "Previous_CGPA": bad_num,
            "Backlog_Count": "2",
            "Attendance_Percentage": "88",
            "Total_CIE_Marks": "36",
        },
    )
    assert resp.status_code == 200
    assert b"Please fix the following input issues" in resp.data
    assert b'value="2"' in resp.data
    assert b'value="88"' in resp.data
    assert b'value="36"' in resp.data


def test_prediction_validation_ranges_and_unsupported_credits(client):
    cse_dept = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    nc_subj = Subject(
        code="CS510",
        name="Zero Credit Seminar",
        department_id=cse_dept.id,
        semester_id=sem5.id,
        credits=0,
        evaluation_scheme="non_credit",
        see_required=False,
    )
    db.session.add(nc_subj)
    db.session.commit()

    cs501 = Subject.query.filter_by(code="CS501").first()
    login_as(client, "student1@test.edu", "StudentPass123!")

    # Out-of-range CGPA, fractional backlog, >100 attendance, >50 CIE
    bad_resp = client.post(
        "/prediction/student",
        data={
            "subject_id": cs501.id,
            "Previous_CGPA": "10.5",
            "Backlog_Count": "1.5",
            "Attendance_Percentage": "105",
            "Total_CIE_Marks": "55",
        },
    )
    assert bad_resp.status_code == 200
    assert b"Previous CGPA must be between 0 and 10." in bad_resp.data
    assert b"Backlog Count must be a non-negative whole number." in bad_resp.data
    assert b"Attendance Percentage must be between 0 and 100." in bad_resp.data
    assert b"Total CIE Marks must be between 0 and 50." in bad_resp.data

    # 0-credit subject rejected cleanly on POST
    nc_resp = client.post(
        "/prediction/student",
        data={
            "subject_id": nc_subj.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "85",
            "Total_CIE_Marks": "40",
        },
    )
    assert nc_resp.status_code == 200
    assert b"Subject Credits must be between 1 and 4" in nc_resp.data


def test_prediction_missing_model_artifact_handled_gracefully(client, tmp_path):
    clear_predictor_cache()
    cs501 = Subject.query.filter_by(code="CS501").first()
    # Point to a guaranteed non-existent path inside tmp_path without touching ml_experiments/
    client.application.config["PREDICTION_MODEL_PATH"] = str(tmp_path / "missing_best_model.joblib")
    marks_before = StudentMark.query.count()

    login_as(client, "student1@test.edu", "StudentPass123!")
    get_resp = client.get(f"/prediction/student?subject_id={cs501.id}")
    assert get_resp.status_code == 200
    assert b"Model Artifact Not Deployed" in get_resp.data

    post_resp = client.post(
        "/prediction/student",
        data={
            "subject_id": cs501.id,
            "Previous_CGPA": "7.9",
            "Backlog_Count": "0",
            "Attendance_Percentage": "84",
            "Total_CIE_Marks": "35",
        },
    )
    assert post_resp.status_code == 200
    assert b"trained ML model artifact" in post_resp.data
    assert b'value="7.9"' in post_resp.data
    assert StudentMark.query.count() == marks_before


def test_prediction_mocked_inference_student_faculty_and_no_official_writes(client, monkeypatch):
    clear_predictor_cache()
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    fac1 = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    admin_user = User.query.filter_by(email="admin@test.edu").first()
    assign1 = FacultySubjectAssignment.query.filter_by(faculty_id=fac1.id, subject_id=cs501.id).first()

    _seed_attendance_and_vtu_cie(stud1, cs501, fac1, admin_user)
    marks_before = StudentMark.query.count()

    observed_calls = []

    class _FakePipeline:
        def predict(self, df):
            observed_calls.append(df.iloc[0].to_dict())
            # Also verify clipping and rounding behavior when returning > 50 or fractional value
            if len(observed_calls) == 1:
                return [38.456]
            return [62.0]

    def _fake_load(self):
        self._pipeline = _FakePipeline()

    monkeypatch.setattr(AcademicPerformancePredictor, "load", _fake_load)

    # Confirm predictor caching returns the same cached instance per path
    p1 = get_predictor()
    p2 = get_predictor()
    assert p1 is p2

    # 1. Student prediction uses authoritative DB values (Attendance=80.0, Total_CIE=40.0, Credits=4)
    login_as(client, "student1@test.edu", "StudentPass123!")
    resp_stud = client.post(
        "/prediction/student",
        data={
            "subject_id": cs501.id,
            "Previous_CGPA": "8.5",
            "Backlog_Count": "0",
            # Attempted spoofing of DB-backed fields must be ignored when DB data exists
            "Attendance_Percentage": "100.0",
            "Total_CIE_Marks": "50.0",
        },
    )
    assert resp_stud.status_code == 200
    assert b"38.46" in resp_stud.data
    assert b"/ 50" in resp_stud.data
    assert b"Experimental" in resp_stud.data
    assert b"Non-official" in resp_stud.data
    assert observed_calls[0] == {
        "Previous_CGPA": 8.5,
        "Backlog_Count": 0,
        "Attendance_Percentage": 80.0,
        "Total_CIE_Marks": 40.0,
        "Subject_Credits": 4.0,
    }
    client.get("/logout", follow_redirects=True)

    # 2. Faculty prediction works for assigned class/student and clips >50 model output to 50.00
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    resp_fac = client.post(
        "/prediction/faculty",
        data={
            "assignment_id": assign1.id,
            "student_id": stud1.id,
            "Previous_CGPA": "9.1",
            "Backlog_Count": "0",
        },
    )
    assert resp_fac.status_code == 200
    assert b"50.00" in resp_fac.data
    assert b"Experimental" in resp_fac.data
    assert b"Non-official" in resp_fac.data

    # Official StudentMark records remain completely untouched
    assert StudentMark.query.count() == marks_before
    clear_predictor_cache()


def test_prediction_csrf_enforced_when_enabled(client, monkeypatch):
    clear_predictor_cache()
    cs501 = Subject.query.filter_by(code="CS501").first()

    class _FakePipeline:
        def predict(self, df):
            return [35.0]

    monkeypatch.setattr(
        AcademicPerformancePredictor,
        "load",
        lambda self: setattr(self, "_pipeline", _FakePipeline()),
    )

    prev_csrf = client.application.config.get("WTF_CSRF_ENABLED", False)
    client.application.config["WTF_CSRF_ENABLED"] = True
    try:
        # Login with CSRF token
        login_page = client.get("/login")
        m_login = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', login_page.data)
        assert m_login is not None
        client.post(
            "/login",
            data={
                "csrf_token": m_login.group(1).decode(),
                "email": "student1@test.edu",
                "password": "StudentPass123!",
            },
            follow_redirects=True,
        )

        # Prediction page includes hidden CSRF token
        page = client.get(f"/prediction/student?subject_id={cs501.id}")
        assert page.status_code == 200
        m_pred = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', page.data)
        assert m_pred is not None

        # Missing CSRF token rejected with 400
        bad_post = client.post(
            "/prediction/student",
            data={
                "subject_id": cs501.id,
                "Previous_CGPA": "8.0",
                "Backlog_Count": "0",
                "Attendance_Percentage": "85",
                "Total_CIE_Marks": "40",
            },
        )
        assert bad_post.status_code == 400

        # Valid CSRF token accepted
        ok_post = client.post(
            "/prediction/student",
            data={
                "csrf_token": m_pred.group(1).decode(),
                "subject_id": cs501.id,
                "Previous_CGPA": "8.0",
                "Backlog_Count": "0",
                "Attendance_Percentage": "85",
                "Total_CIE_Marks": "40",
            },
        )
        assert ok_post.status_code == 200
        assert b"35.00" in ok_post.data
    finally:
        client.application.config["WTF_CSRF_ENABLED"] = prev_csrf
        clear_predictor_cache()


def test_prediction_corrupted_model_load_and_inference_errors_hide_internals(client, monkeypatch):
    clear_predictor_cache()
    cs501 = Subject.query.filter_by(code="CS501").first()
    login_as(client, "student1@test.edu", "StudentPass123!")

    # 1. Simulate sklearn/joblib ValueError during load()
    def _corrupt_load(self):
        raise ValueError("secret_pickle_dtype_error at /internal/server/path/model.joblib")

    monkeypatch.setattr(AcademicPerformancePredictor, "load", _corrupt_load)
    resp1 = client.post(
        "/prediction/student",
        data={
            "subject_id": cs501.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "88",
            "Total_CIE_Marks": "40",
        },
    )
    assert resp1.status_code == 200
    assert b"could not be loaded or executed cleanly" in resp1.data
    assert b"secret_pickle_dtype_error" not in resp1.data
    assert b"/internal/server/path" not in resp1.data

    # 2. Simulate TypeError raised inside _pipeline.predict()
    clear_predictor_cache()

    class _BrokenPipeline:
        def predict(self, df):
            raise TypeError("internal sklearn ndarray mismatch traceback detail")

    monkeypatch.setattr(
        AcademicPerformancePredictor,
        "load",
        lambda self: setattr(self, "_pipeline", _BrokenPipeline()),
    )
    resp2 = client.post(
        "/prediction/student",
        data={
            "subject_id": cs501.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "88",
            "Total_CIE_Marks": "40",
        },
    )
    assert resp2.status_code == 200
    assert b"could not be loaded or executed cleanly" in resp2.data
    assert b"internal sklearn ndarray mismatch" not in resp2.data
    clear_predictor_cache()


def test_prediction_excludes_cie_only_and_non_credit_with_nonzero_credits(client, monkeypatch):
    clear_predictor_cache()
    cse = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()

    cie_only = Subject(
        code="CS581",
        name="Technical Seminar",
        department_id=cse.id,
        semester_id=sem5.id,
        credits=2,
        subject_type="Theory",
        evaluation_scheme="regular_theory",
        see_required=False,
    )
    non_credit_4cr = Subject(
        code="CS582",
        name="Audit Non-Credit With 4",
        department_id=cse.id,
        semester_id=sem5.id,
        credits=4,
        subject_type="Theory",
        evaluation_scheme="non_credit",
        see_required=True,
    )
    db.session.add_all([cie_only, non_credit_4cr])
    db.session.commit()

    called = []
    monkeypatch.setattr(
        AcademicPerformancePredictor,
        "predict_single",
        lambda self, f: called.append(f) or 30.0,
    )

    login_as(client, "student1@test.edu", "StudentPass123!")

    # CIE-only course: UI explains non-applicability, button disabled, and forged POST is rejected
    get_cie = client.get(f"/prediction/student?subject_id={cie_only.id}")
    assert get_cie.status_code == 200
    assert b"SEE Prediction Not Applicable" in get_cie.data
    assert b"CIE-Only" in get_cie.data
    post_cie = client.post(
        "/prediction/student",
        data={
            "subject_id": cie_only.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "90",
            "Total_CIE_Marks": "42",
        },
    )
    assert post_cie.status_code == 200
    assert b"CIE-Only" in post_cie.data
    assert b"Estimated SEE Score" not in post_cie.data

    # Non-credit course even with credits=4: rejected cleanly
    post_nc = client.post(
        "/prediction/student",
        data={
            "subject_id": non_credit_4cr.id,
            "Previous_CGPA": "8.0",
            "Backlog_Count": "0",
            "Attendance_Percentage": "90",
            "Total_CIE_Marks": "42",
        },
    )
    assert post_nc.status_code == 200
    assert b"Non-Credit Mandatory" in post_nc.data
    assert b"Estimated SEE Score" not in post_nc.data
    assert called == []


def test_prediction_cross_section_inactive_users_assignments_and_subjects(client):
    cse = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    sec_a = Section.query.filter_by(name="A").first()
    sec_b = Section.query.filter_by(name="B").first()
    stud_role = Role.query.filter_by(name="student").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    fac1 = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    assign1 = FacultySubjectAssignment.query.filter_by(faculty_id=fac1.id, subject_id=cs501.id).first()

    # Same dept & sem (CSE Sem 5), different section (Sec B)
    u_sec_b = User(email="stud_b@test.edu", full_name="Sec B Student", role_id=stud_role.id, is_active=True)
    u_sec_b.set_password("StudentPass123!")
    # Inactive student in Sec A
    u_inactive = User(email="stud_inact@test.edu", full_name="Inactive Student", role_id=stud_role.id, is_active=False)
    u_inactive.set_password("StudentPass123!")
    db.session.add_all([u_sec_b, u_inactive])
    db.session.flush()

    stud_sec_b = StudentProfile(
        user_id=u_sec_b.id, roll_number="CSE002", department_id=cse.id, semester_id=sem5.id, section_id=sec_b.id
    )
    stud_inact = StudentProfile(
        user_id=u_inactive.id, roll_number="CSE003", department_id=cse.id, semester_id=sem5.id, section_id=sec_a.id
    )
    # Inactive subject in CSE Sem 5
    inact_subj = Subject(code="CS599", name="Archived Subject", department_id=cse.id, semester_id=sem5.id, credits=3, is_active=False)
    # Inactive faculty assignment for FAC001
    inact_assign = FacultySubjectAssignment(
        faculty_id=fac1.id, subject_id=cs501.id, department_id=cse.id, semester_id=sem5.id, section_id=sec_b.id, is_active=False
    )
    db.session.add_all([stud_sec_b, stud_inact, inact_subj, inact_assign])
    db.session.commit()

    login_as(client, "faculty@test.edu", "FacultyPass123!")
    assert client.get(f"/prediction/faculty?assignment_id={assign1.id}&student_id={stud_sec_b.id}").status_code == 403
    assert client.post(
        "/prediction/faculty",
        data={"assignment_id": assign1.id, "student_id": stud_sec_b.id, "Previous_CGPA": "8.0", "Backlog_Count": "0"},
    ).status_code == 403
    assert client.get(f"/prediction/faculty?assignment_id={assign1.id}&student_id={stud_inact.id}").status_code == 403
    assert client.get(f"/prediction/faculty?assignment_id={inact_assign.id}").status_code == 403
    client.get("/logout", follow_redirects=True)

    login_as(client, "student1@test.edu", "StudentPass123!")
    assert client.get(f"/prediction/student?subject_id={inact_subj.id}").status_code == 403


def test_prediction_enrollment_academic_year_scope(client):
    cse = Department.query.filter_by(code="CSE").first()
    sem3 = Semester.query.filter_by(number=3).first()
    sem5 = Semester.query.filter_by(number=5).first()
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    current_ay = AcademicYear.query.filter_by(is_current=True).first()

    old_ay = AcademicYear(name="2025-2026", start_date=date(2025, 8, 1), end_date=date(2026, 5, 31), is_current=False)
    old_subj = Subject(code="CS301", name="Data Structures (Old)", department_id=cse.id, semester_id=sem3.id, credits=4)
    cur_backlog_subj = Subject(code="CS302", name="Computer Organization (Backlog)", department_id=cse.id, semester_id=sem3.id, credits=3)
    db.session.add_all([old_ay, old_subj, cur_backlog_subj])
    db.session.flush()

    db.session.add_all([
        StudentEnrollment(
            student_id=stud1.id, subject_id=old_subj.id, academic_year_id=old_ay.id, semester_id=sem3.id, status="enrolled"
        ),
        StudentEnrollment(
            student_id=stud1.id, subject_id=cur_backlog_subj.id, academic_year_id=current_ay.id, semester_id=sem3.id, status="enrolled"
        ),
    ])
    db.session.commit()

    allowed_codes = {s.code for s in get_student_allowed_subjects(stud1)}
    assert "CS501" in allowed_codes
    assert "CS302" in allowed_codes  # Current-year backlog/elective preserved
    assert "CS301" not in allowed_codes  # Historical academic year excluded

    login_as(client, "student1@test.edu", "StudentPass123!")
    assert client.get(f"/prediction/student?subject_id={cur_backlog_subj.id}").status_code == 200
    assert client.get(f"/prediction/student?subject_id={old_subj.id}").status_code == 403


def test_prediction_cache_mtime_invalidation_and_thread_safety(tmp_path):
    clear_predictor_cache()
    placeholder = tmp_path / "artifact_placeholder.bin"
    placeholder.write_bytes(b"v1")
    os.utime(placeholder, (1_700_000_000, 1_700_000_000))

    p1 = get_predictor(str(placeholder))
    p2 = get_predictor(str(placeholder))
    assert p1 is p2

    # Concurrent reads return the exact same cached predictor cleanly
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: get_predictor(str(placeholder)), range(8)))
    assert all(r is p1 for r in results)

    # Updating artifact mtime refreshes the cached instance
    os.utime(placeholder, (1_700_000_050, 1_700_000_050))
    p3 = get_predictor(str(placeholder))
    assert p3 is not p1
    clear_predictor_cache()


def test_prediction_ipcc_practical_cie_dx_note_and_negative_clipping(client, monkeypatch):
    clear_predictor_cache()
    cse = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    stud1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    fac1 = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    admin_user = User.query.filter_by(email="admin@test.edu").first()
    ay = AcademicYear.query.filter_by(is_current=True).first()

    ipcc_subj = Subject(
        code="CS502",
        name="Operating Systems IPCC",
        department_id=cse.id,
        semester_id=sem5.id,
        credits=4,
        subject_type="Theory",
        evaluation_scheme="ipcc",
        see_required=True,
    )
    lab_subj = Subject(
        code="CSL506",
        name="OS Lab",
        department_id=cse.id,
        semester_id=sem5.id,
        credits=1,
        subject_type="Lab",
        evaluation_scheme="standalone_practical",
        see_required=True,
    )
    db.session.add_all([ipcc_subj, lab_subj])
    db.session.flush()

    ia_type = AssessmentType.query.filter_by(name="Internal Assessment").first()
    assign_type = AssessmentType.query.filter_by(name="Assignment").first()
    prac_type = AssessmentType.query.filter_by(name="Practical Assessment").first()

    # IPCC CIE: IA1=20/25, IA2=20/25 -> 12/15; CCA=8/10; Record=12/15; Test=8/10 -> Total = 40.0/50
    ipcc_assessments = [
        Assessment(name="IPCC IA1", assessment_type_id=ia_type.id, subject_id=ipcc_subj.id, semester_id=sem5.id, academic_year_id=ay.id, max_marks=25.0, passing_marks=10.0, vtu_component="ia1", created_by=admin_user.id),
        Assessment(name="IPCC IA2", assessment_type_id=ia_type.id, subject_id=ipcc_subj.id, semester_id=sem5.id, academic_year_id=ay.id, max_marks=25.0, passing_marks=10.0, vtu_component="ia2", created_by=admin_user.id),
        Assessment(name="IPCC CCA", assessment_type_id=assign_type.id, subject_id=ipcc_subj.id, semester_id=sem5.id, academic_year_id=ay.id, max_marks=10.0, passing_marks=4.0, vtu_component="cca", created_by=admin_user.id),
        Assessment(name="IPCC Rec", assessment_type_id=prac_type.id, subject_id=ipcc_subj.id, semester_id=sem5.id, academic_year_id=ay.id, max_marks=15.0, passing_marks=6.0, vtu_component="practical_record", created_by=admin_user.id),
        Assessment(name="IPCC Test", assessment_type_id=prac_type.id, subject_id=ipcc_subj.id, semester_id=sem5.id, academic_year_id=ay.id, max_marks=10.0, passing_marks=4.0, vtu_component="practical_test", created_by=admin_user.id),
    ]
    # Standalone Practical CIE (60:40): Record=24/30, Test=16/20 -> Total = 40.0/50
    lab_assessments = [
        Assessment(name="Lab Rec", assessment_type_id=prac_type.id, subject_id=lab_subj.id, semester_id=sem5.id, academic_year_id=ay.id, max_marks=30.0, passing_marks=12.0, vtu_component="practical_record", created_by=admin_user.id),
        Assessment(name="Lab Test", assessment_type_id=prac_type.id, subject_id=lab_subj.id, semester_id=sem5.id, academic_year_id=ay.id, max_marks=20.0, passing_marks=8.0, vtu_component="practical_test", created_by=admin_user.id),
    ]
    db.session.add_all(ipcc_assessments + lab_assessments)
    db.session.flush()

    for assess, score in zip(ipcc_assessments, [20.0, 20.0, 8.0, 12.0, 8.0]):
        db.session.add(StudentMark(assessment_id=assess.id, student_id=stud1.id, marks_obtained=score, entered_by=fac1.user_id))
    for assess, score in zip(lab_assessments, [24.0, 16.0]):
        db.session.add(StudentMark(assessment_id=assess.id, student_id=stud1.id, marks_obtained=score, entered_by=fac1.user_id))

    # 80% attendance (4/5) without condonation -> VTU status DX while still extracting Total CIE
    for idx in range(5):
        s_date = date(2026, 10, 1) + timedelta(days=idx)
        sess = AttendanceSession(subject_id=ipcc_subj.id, faculty_id=fac1.id, department_id=cse.id, semester_id=sem5.id, section_id=stud1.section_id, session_date=s_date)
        db.session.add(sess)
        db.session.flush()
        db.session.add(AttendanceRecord(session_id=sess.id, student_id=stud1.id, subject_id=ipcc_subj.id, attendance_date=s_date, status="Present" if idx < 4 else "Absent", marked_by=fac1.user_id))
    db.session.commit()

    ext_ipcc = extract_student_subject_features(stud1, ipcc_subj)
    assert ext_ipcc["fields"]["Total_CIE_Marks"]["available_in_db"] is True
    assert ext_ipcc["fields"]["Total_CIE_Marks"]["value"] == 40.0
    assert "DX" in (ext_ipcc["vtu_status_note"] or "")

    ext_lab = extract_student_subject_features(stud1, lab_subj)
    assert ext_lab["fields"]["Total_CIE_Marks"]["available_in_db"] is True
    assert ext_lab["fields"]["Total_CIE_Marks"]["value"] == 40.0

    # Mock negative prediction -> verify clipping to 0.00 and DX note rendered in UI
    class _NegPipeline:
        def predict(self, df):
            return [-7.5]

    monkeypatch.setattr(
        AcademicPerformancePredictor,
        "load",
        lambda self: setattr(self, "_pipeline", _NegPipeline()),
    )
    login_as(client, "student1@test.edu", "StudentPass123!")
    resp = client.post(
        "/prediction/student",
        data={"subject_id": ipcc_subj.id, "Previous_CGPA": "5.5", "Backlog_Count": "3"},
    )
    assert resp.status_code == 200
    assert b"0.00" in resp.data
    assert b"Official VTU status based on recorded data is currently DX" in resp.data
    clear_predictor_cache()


def test_prediction_malformed_vtu_grade_card_falls_back_safely(client, monkeypatch):
    cs501 = Subject.query.filter_by(code="CS501").first()

    def _boom_grade_card(*args, **kwargs):
        raise ValueError("secret_corrupt_mark_internal_detail")

    monkeypatch.setattr("services.prediction_service.get_student_vtu_grade_card", _boom_grade_card)
    login_as(client, "student1@test.edu", "StudentPass123!")
    resp = client.get(f"/prediction/student?subject_id={cs501.id}")
    assert resp.status_code == 200
    assert b"Manual Input Required" in resp.data
    assert b"Could not extract VTU CIE automatically" in resp.data
    assert b"secret_corrupt_mark_internal_detail" not in resp.data


def test_prediction_model_path_anchored_to_project_root_regardless_of_cwd(client, monkeypatch, tmp_path):
    """Relative paths and default model resolution stay anchored to project root when CWD differs."""
    clear_predictor_cache()
    expected = os.path.normpath(
        os.path.join(
            PROJECT_ROOT,
            "ml_experiments",
            "outputs",
            "train_val_test",
            "best_model_overall.joblib",
        )
    )
    monkeypatch.chdir(tmp_path)

    # Default app config resolves to project root, not tmp_path
    assert resolve_model_path() == expected

    # Relative PREDICTION_MODEL_PATH in config also resolves relative to project root
    prev_cfg = client.application.config.get("PREDICTION_MODEL_PATH")
    client.application.config["PREDICTION_MODEL_PATH"] = "ml_experiments/outputs/train_val_test/best_model_overall.joblib"
    try:
        assert resolve_model_path() == expected
        assert resolve_model_path("ml_experiments/outputs/train_val_test/best_model_overall.joblib") == expected
        if os.path.isfile(expected):
            assert is_model_artifact_available() is True
            cs501 = Subject.query.filter_by(code="CS501").first()
            login_as(client, "student1@test.edu", "StudentPass123!")
            get_resp = client.get(f"/prediction/student?subject_id={cs501.id}")
            assert get_resp.status_code == 200
            assert b"Model Artifact Not Deployed" not in get_resp.data
            post_resp = client.post(
                "/prediction/student",
                data={
                    "subject_id": cs501.id,
                    "Previous_CGPA": "8.2",
                    "Backlog_Count": "0",
                    "Attendance_Percentage": "85",
                    "Total_CIE_Marks": "40",
                },
            )
            assert post_resp.status_code == 200
            assert b"Estimated SEE Score" in post_resp.data
    finally:
        client.application.config["PREDICTION_MODEL_PATH"] = prev_cfg
        clear_predictor_cache()
