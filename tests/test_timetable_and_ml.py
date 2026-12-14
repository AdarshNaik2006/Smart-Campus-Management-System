import io
from datetime import time as dt_time
import openpyxl
import pandas as pd
from database.db import db
from database.models import (
    AcademicCalendar,
    Assessment,
    Department,
    FacultyProfile,
    Role,
    Section,
    Semester,
    StudentProfile,
    Subject,
    Timetable,
    TimetableChangeRequest,
    User,
)
from services.marks_service import evaluate_rule_based_student_support, save_assessment_marks
from ml_experiments.evaluate_models import evaluate_models_for_dataframe
from ml_experiments.predictor import AcademicPerformancePredictor
from ml_experiments.test_cases import generate_test_cases
from tests.conftest import login_as


def test_timetable_csv_import_validation_and_change_request(client):
    login_as(client, "admin@test.edu", "AdminPass123!")

    # CSV with 1 valid row and 1 invalid row (bad dept + bad time)
    csv_content = (
        "department_code,semester,section,subject_code,faculty_employee_id,day_of_week,start_time,end_time,classroom\n"
        "CSE,5,A,CS501,FAC001,Monday,09:00,10:00,Room 301\n"
        "BADDEPT,5,A,CS501,FAC001,Funday,11:00,10:00,Room 302\n"
    )
    resp = client.post(
        "/timetable/admin/import",
        data={"timetable_file": (io.BytesIO(csv_content.encode("utf-8")), "tt.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Imported 1 valid timetable row(s)." in resp.data
    assert b"Row 3:" in resp.data
    tt = Timetable.query.filter_by(day_of_week="Monday", classroom="Room 301").first()
    assert tt is not None
    client.get("/logout", follow_redirects=True)

    # Faculty suggests timetable change
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    cse = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    sec_a = Section.query.filter_by(name="A").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    client.post(
        "/timetable/faculty/suggest-change",
        data={
            "timetable_id": tt.id,
            "department_id": cse.id,
            "semester_id": sem5.id,
            "section_id": sec_a.id,
            "subject_id": cs501.id,
            "proposed_day": "Tuesday",
            "proposed_start_time": "10:00",
            "proposed_end_time": "11:00",
            "proposed_classroom": "Room 305",
            "reason": "Lab conflict on Monday morning",
        },
        follow_redirects=True,
    )
    cr = TimetableChangeRequest.query.first()
    assert cr is not None and cr.status == "pending"
    client.get("/logout", follow_redirects=True)

    # Admin approves suggestion -> timetable entry updates automatically
    login_as(client, "admin@test.edu", "AdminPass123!")
    client.post(f"/timetable/admin/change-request/{cr.id}/approve", follow_redirects=True)
    updated_tt = db.session.get(Timetable, tt.id)
    assert updated_tt.day_of_week == "Tuesday"
    assert updated_tt.classroom == "Room 305"

    # Excel (.xlsx) import with datetime.time and float semester (5.0)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["department_code", "semester", "section", "subject_code", "faculty_employee_id", "day_of_week", "start_time", "end_time", "classroom"])
    ws.append(["CSE", 5.0, "A", "CS501", "FAC001", "Wednesday", dt_time(14, 0), dt_time(15, 0), "Lab 1"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_buf.seek(0)
    xlsx_resp = client.post(
        "/timetable/admin/import",
        data={"timetable_file": (xlsx_buf, "tt.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Imported 1 valid timetable row(s)." in xlsx_resp.data
    assert Timetable.query.filter_by(day_of_week="Wednesday", start_time="14:00", classroom="Lab 1").first() is not None

    # Overlapping schedule conflict rejected cleanly
    from database.models import FacultyProfile
    fac1 = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    conflict_resp = client.post(
        "/timetable/admin/save",
        data={
            "department_id": cse.id,
            "semester_id": sem5.id,
            "section_id": sec_a.id,
            "subject_id": cs501.id,
            "faculty_id": fac1.id,
            "day_of_week": "Wednesday",
            "start_time": "14:30",
            "end_time": "15:30",
            "classroom": "Lab 2",
        },
        follow_redirects=True,
    )
    assert b"Schedule conflict" in conflict_resp.data

    # Academic Calendar add & delete
    client.post(
        "/timetable/calendar/add",
        data={"title": "Midterm Week", "event_type": "exam", "start_date": "2026-12-20"},
        follow_redirects=True,
    )
    ev = AcademicCalendar.query.filter_by(title="Midterm Week").first()
    assert ev is not None
    client.post(f"/timetable/calendar/{ev.id}/delete", follow_redirects=True)
    assert AcademicCalendar.query.filter_by(id=ev.id).first() is None


def test_timetable_import_conflict_detection_csv_and_xlsx(client):
    ece = Department.query.filter_by(code="ECE").first()
    fac_role = Role.query.filter_by(name="faculty").first()

    # Add second active faculty (FAC002) and ensure CSE/ECE subjects exist for isolated conflict checks
    u2 = User(email="faculty2@test.edu", full_name="Prof. Ada", role_id=fac_role.id, is_active=True)
    u2.set_password("FacultyPass123!")
    db.session.add(u2)
    db.session.flush()
    fac2 = FacultyProfile(user_id=u2.id, employee_id="FAC002", department_id=ece.id)
    db.session.add(fac2)
    db.session.commit()

    login_as(client, "admin@test.edu", "AdminPass123!")

    # 1. Intra-CSV conflicts:
    # - Row 2 (valid): CSE Sem 5 Sec A, CS501, FAC001, Monday 09:00-10:00, Room 401
    # - Row 3 (valid back-to-back): CSE Sem 5 Sec A, CS501, FAC001, Monday 10:00-11:00, Room 401
    # - Row 4 (class overlap with Row 2, different faculty & room): CSE Sem 5 Sec A, CS501, FAC002, Monday 09:30-10:30, Room 402
    # - Row 5 (faculty overlap with Row 2, different class & room): ECE Sem 3 Sec B, EC301, FAC001, Monday 09:15-09:45, Room 403
    # - Row 6 (room overlap with Row 2, different class & faculty, case-insensitive): ECE Sem 3 Sec B, EC301, FAC002, Monday 09:00-09:30, room 401
    csv_intra = (
        "department_code,semester,section,subject_code,faculty_employee_id,day_of_week,start_time,end_time,classroom\n"
        "CSE,5,A,CS501,FAC001,Monday,09:00,10:00,Room 401\n"
        "CSE,5,A,CS501,FAC001,Monday,10:00,11:00,Room 401\n"
        "CSE,5,A,CS501,FAC002,Monday,09:30,10:30,Room 402\n"
        "ECE,3,B,EC301,FAC001,Monday,09:15,09:45,Room 403\n"
        "ECE,3,B,EC301,FAC002,Monday,09:00,09:30,room 401\n"
    )
    resp1 = client.post(
        "/timetable/admin/import",
        data={"timetable_file": (io.BytesIO(csv_intra.encode("utf-8")), "intra_conflicts.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp1.status_code == 200
    assert b"Imported 2 valid timetable row(s)." in resp1.data
    assert b"Row 4: Schedule conflict: This class already has CS501" in resp1.data
    assert b"Row 5: Schedule conflict: Selected faculty is already scheduled for CS501" in resp1.data
    assert b"Row 6: Schedule conflict: Classroom &#39;room 401&#39; is already booked" in resp1.data or b"Row 6: Schedule conflict: Classroom 'room 401' is already booked" in resp1.data
    assert Timetable.query.filter_by(day_of_week="Monday").count() == 2

    # 2. Conflicts against existing DB records (both CSV and XLSX)
    csv_existing = (
        "department_code,semester,section,subject_code,faculty_employee_id,day_of_week,start_time,end_time,classroom\n"
        "CSE,5,A,CS501,FAC002,Monday,09:30,10:00,Room 404\n"
        "ECE,3,B,EC301,FAC001,Monday,10:30,11:30,Room 405\n"
        "ECE,3,B,EC301,FAC002,Monday,10:00,10:45,ROOM 401\n"
        "ECE,3,B,EC301,FAC002,Monday,10:00,11:00,Room 406\n"
    )
    resp2 = client.post(
        "/timetable/admin/import",
        data={"timetable_file": (io.BytesIO(csv_existing.encode("utf-8")), "existing_conflicts.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Imported 1 valid timetable row(s)." in resp2.data
    assert b"Row 2: Schedule conflict: This class already has CS501" in resp2.data
    assert b"Row 3: Schedule conflict: Selected faculty is already scheduled for CS501" in resp2.data
    assert b"Row 4: Schedule conflict: Classroom &#39;ROOM 401&#39; is already booked" in resp2.data or b"Row 4: Schedule conflict: Classroom 'ROOM 401' is already booked" in resp2.data
    assert Timetable.query.filter_by(day_of_week="Monday").count() == 3

    # 3. XLSX import rejects conflicting slot without creating any row
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["department_code", "semester", "section", "subject_code", "faculty_employee_id", "day_of_week", "start_time", "end_time", "classroom"])
    ws.append(["ECE", 3.0, "B", "EC301", "FAC002", "Monday", dt_time(10, 30), dt_time(11, 30), "Room 499"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_buf.seek(0)
    resp3 = client.post(
        "/timetable/admin/import",
        data={"timetable_file": (xlsx_buf, "conflict.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Imported 0 valid timetable row(s)" not in resp3.data
    assert b"Row 2: Schedule conflict: This class already has EC301" in resp3.data
    assert Timetable.query.filter_by(classroom="Room 499").first() is None


def test_timetable_change_request_approval_rejects_conflicts_and_preserves_records(client):
    cse = Department.query.filter_by(code="CSE").first()
    ece = Department.query.filter_by(code="ECE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    sem3 = Semester.query.filter_by(number=3).first()
    sec_a = Section.query.filter_by(name="A").first()
    sec_b = Section.query.filter_by(name="B").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    ec301 = Subject.query.filter_by(code="EC301").first()
    fac1 = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    fac_role = Role.query.filter_by(name="faculty").first()

    u2 = User(email="fac_cr2@test.edu", full_name="Prof. Turing", role_id=fac_role.id, is_active=True)
    u2.set_password("FacultyPass123!")
    db.session.add(u2)
    db.session.flush()
    fac2 = FacultyProfile(user_id=u2.id, employee_id="FAC002", department_id=ece.id)
    db.session.add(fac2)
    db.session.flush()

    # Existing timetable slots:
    # - tt_cse: CSE Sem 5 Sec A, CS501, FAC001, Thursday 09:00-10:00, Room 501
    # - tt_ece: ECE Sem 3 Sec B, EC301, FAC002, Thursday 11:00-12:00, Room 502
    tt_cse = Timetable(
        department_id=cse.id, semester_id=sem5.id, section_id=sec_a.id,
        subject_id=cs501.id, faculty_id=fac1.id,
        day_of_week="Thursday", start_time="09:00", end_time="10:00", classroom="Room 501",
    )
    tt_ece = Timetable(
        department_id=ece.id, semester_id=sem3.id, section_id=sec_b.id,
        subject_id=ec301.id, faculty_id=fac2.id,
        day_of_week="Thursday", start_time="11:00", end_time="12:00", classroom="Room 502",
    )
    db.session.add_all([tt_cse, tt_ece])
    db.session.flush()

    # Change requests that trigger each conflict type:
    # 1) Class conflict: new slot (timetable_id=None) for CSE Sem 5 Sec A overlapping tt_cse (09:30-10:30)
    req_class = TimetableChangeRequest(
        timetable_id=None, faculty_id=fac2.id,
        department_id=cse.id, semester_id=sem5.id, section_id=sec_a.id, subject_id=cs501.id,
        proposed_day="Thursday", proposed_start_time="09:30", proposed_end_time="10:30",
        proposed_classroom="Room 599", reason="Extra class", status="pending",
    )
    # 2) Faculty conflict: move tt_cse (FAC001) into Thursday 11:30-12:30 while another slot uses FAC001? Wait:
    # Check Room conflict first: move tt_cse (FAC001) to Thursday 11:30-12:30 in Room 502 (occupied by tt_ece)
    req_room = TimetableChangeRequest(
        timetable_id=tt_cse.id, faculty_id=fac1.id,
        department_id=cse.id, semester_id=sem5.id, section_id=sec_a.id, subject_id=cs501.id,
        proposed_day="Thursday", proposed_start_time="11:30", proposed_end_time="12:30",
        proposed_classroom="Room 502", reason="Move to Room 502", status="pending",
    )
    # 3) Faculty conflict: FAC002 (who has tt_ece Thursday 11:00-12:00) requests new CSE Sem 5 Sec A slot Thursday 11:00-12:00 in Room 503
    req_fac = TimetableChangeRequest(
        timetable_id=None, faculty_id=fac2.id,
        department_id=cse.id, semester_id=sem5.id, section_id=sec_a.id, subject_id=cs501.id,
        proposed_day="Thursday", proposed_start_time="11:00", proposed_end_time="12:00",
        proposed_classroom="Room 503", reason="FAC002 overlap test", status="pending",
    )
    # 4) Valid self-update: move tt_cse from 09:00-10:00 to 09:30-10:30 (overlaps old self only -> ignore_entry_id allows)
    req_self_ok = TimetableChangeRequest(
        timetable_id=tt_cse.id, faculty_id=fac1.id,
        department_id=cse.id, semester_id=sem5.id, section_id=sec_a.id, subject_id=cs501.id,
        proposed_day="Thursday", proposed_start_time="09:30", proposed_end_time="10:30",
        proposed_classroom="Room 501", reason="Shift by 30 mins", status="pending",
    )
    db.session.add_all([req_class, req_room, req_fac, req_self_ok])
    db.session.commit()

    login_as(client, "admin@test.edu", "AdminPass123!")

    # Reject class conflict -> request remains pending, tt_cse unchanged, count stays 2
    r1 = client.post(f"/timetable/admin/change-request/{req_class.id}/approve", data={"admin_remarks": "Try"}, follow_redirects=True)
    assert b"Schedule conflict: This class already has CS501" in r1.data
    assert db.session.get(TimetableChangeRequest, req_class.id).status == "pending"
    assert db.session.get(TimetableChangeRequest, req_class.id).reviewed_by is None
    assert Timetable.query.filter_by(day_of_week="Thursday").count() == 2

    # Reject room conflict -> request remains pending, tt_cse remains 09:00-10:00 Room 501
    r2 = client.post(f"/timetable/admin/change-request/{req_room.id}/approve", follow_redirects=True)
    assert b"Schedule conflict: Classroom &#39;Room 502&#39; is already booked" in r2.data or b"Schedule conflict: Classroom 'Room 502' is already booked" in r2.data
    assert db.session.get(TimetableChangeRequest, req_room.id).status == "pending"
    assert db.session.get(Timetable, tt_cse.id).start_time == "09:00"
    assert db.session.get(Timetable, tt_cse.id).classroom == "Room 501"

    # Reject faculty conflict -> request remains pending, no new slot created
    r3 = client.post(f"/timetable/admin/change-request/{req_fac.id}/approve", follow_redirects=True)
    assert b"Schedule conflict: Selected faculty is already scheduled for EC301" in r3.data
    assert db.session.get(TimetableChangeRequest, req_fac.id).status == "pending"
    assert Timetable.query.filter_by(classroom="Room 503").first() is None

    # Valid self-reschedule (ignore_entry_id=tt_cse.id) succeeds cleanly
    r4 = client.post(f"/timetable/admin/change-request/{req_self_ok.id}/approve", follow_redirects=True)
    assert b"Timetable change request approved and timetable updated." in r4.data
    assert db.session.get(TimetableChangeRequest, req_self_ok.id).status == "approved"
    assert db.session.get(Timetable, tt_cse.id).start_time == "09:30"
    assert db.session.get(Timetable, tt_cse.id).end_time == "10:30"


def test_marks_validation_rule_based_alerts_and_reports(client):
    s1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
    assess = Assessment.query.filter_by(name="IA-1").first()

    # Enter low marks (8/30 = 26.67%) -> triggers rule-based alert
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    resp = client.post(
        "/marks/faculty",
        data={
            "assessment_id": assess.id,
            f"marks_{s1.id}": "8",
            f"remarks_{s1.id}": "Needs review",
        },
        follow_redirects=True,
    )
    assert b"Saved marks for 1 student(s)." in resp.data

    # Exceeding max marks (35/30) must be rejected
    resp_err = client.post(
        "/marks/faculty",
        data={
            "assessment_id": assess.id,
            f"marks_{s1.id}": "35",
        },
        follow_redirects=True,
    )
    assert b"must be between 0 and 30" in resp_err.data

    sup = evaluate_rule_based_student_support(s1.id)
    assert sup["needs_support"] is True
    assert sup["rule_label"] == "Rule-Based Academic Alert"

    # Analytics page renders cleanly and restricts faculty to own department
    ece = Department.query.filter_by(code="ECE").first()
    analytics_resp = client.get(f"/analytics/?department_id={ece.id}")
    assert analytics_resp.status_code == 200
    assert b"Rule-Based Academic Alerts" in analytics_resp.data
    assert b"ECE001" not in analytics_resp.data
    client.get("/logout", follow_redirects=True)

    # Student marks page shows Semester Progress
    login_as(client, "student1@test.edu", "StudentPass123!")
    stud_marks_resp = client.get("/marks/student")
    assert stud_marks_resp.status_code == 200
    assert b"Semester Progress" in stud_marks_resp.data
    assert b"5th Semester" in stud_marks_resp.data
    client.get("/logout", follow_redirects=True)

    # Admin report exports (CSV and XLSX)
    login_as(client, "admin@test.edu", "AdminPass123!")
    csv_rep = client.get("/admin/reports/export/academic_progress?format=csv")
    assert csv_rep.status_code == 200
    assert b"CSE001" in csv_rep.data

    xlsx_rep = client.get("/admin/reports/export/marks?format=xlsx")
    assert xlsx_rep.status_code == 200
    assert "spreadsheetml" in xlsx_rep.mimetype


def test_ml_experiments_pipeline_smoke(tmp_path):
    """Verify the new Smart Campus SEE prediction ML workflow."""

    from ml_experiments.preprocess import (
        FEATURE_EXPERIMENTS,
        prepare_features_and_target,
    )

    from ml_experiments.train_models import train_experiment
    import os

    # Create a synthetic dataset with 60 students
    # and 5 subject records per student.
    records = []

    for student in range(60):

        previous_cgpa = 5.0 + (student % 45) * 0.1
        backlog_count = student % 4

        for subject in range(5):

            subject_number = (student + subject) % 8 + 1

            attendance = (
                60 + ((student * 7 + subject * 11) % 41)
            )

            ia1 = (student * 2 + subject * 3) % 26
            ia2 = (student * 5 + subject * 7) % 26

            iat = round((ia1 + ia2) / 2, 2)

            cce = (student * 3 + subject * 5) % 26
            total_cie = round(iat + cce, 2)

            see = (
                total_cie * 0.45
                + previous_cgpa * 1.5
                + attendance * 0.08
                - backlog_count * 1.5
                + subject * 0.4
            )

            actual_see = round(
                max(0, min(50, see)), 2
            )

            records.append({
                "Student_ID": f"STU{student + 1:03d}",
                "Previous_CGPA": previous_cgpa,
                "Backlog_Count": backlog_count,
                "Subject_ID": f"SUB{subject_number:02d}",
                "Subject_Credits": 1 + (subject_number % 4),
                "Attendance_Percentage": attendance,
                "IA_Test_1_Marks": ia1,
                "IA_Test_2_Marks": ia2,
                "IAT_Marks": iat,
                "CCE_Marks": cce,
                "Total_CIE_Marks": total_cie,
                "Actual_SEE_Marks": actual_see,
            })

    df = pd.DataFrame(records)

    out_dir = str(tmp_path / "ml_out")

    # Phase 1: Train seven models for each feature experiment.
    total_models = 0

    for feature_set in FEATURE_EXPERIMENTS:

        trained, *_ = train_experiment(
            df,
            feature_set=feature_set,
            output_dir=out_dir,
        )

        assert len(trained) == 7
        total_models += len(trained)

    assert total_models == 28

    # Phase 2: Evaluate models using validation data
    # and perform final testing using the selected model.
    (
        regression_table,
        classification_table,
        final_test_table,
    ) = evaluate_models_for_dataframe(
        df,
        output_dir=out_dir,
    )

    assert len(regression_table) == 28
    assert len(classification_table) == 28
    assert len(final_test_table) == 1

    assert {"MAE", "RMSE", "R2"}.issubset(
        regression_table.columns
    )

    assert {"Accuracy", "Precision", "Recall", "F1_Score"}.issubset(
        classification_table.columns
    )

    assert {"Experiment", "Model", "MAE", "RMSE", "R2"}.issubset(
        final_test_table.columns
    )

    # Verify all expected model files were generated.
    model_files = [
        name for name in os.listdir(out_dir)
        if name.endswith(".joblib")
        and name.startswith("experiment_")
    ]

    assert len(model_files) == 28

    # Verify validation confusion matrices.
    validation_matrices = [
        name for name in os.listdir(out_dir)
        if name.startswith("validation_confusion_matrix_")
        and name.endswith(".csv")
    ]

    assert len(validation_matrices) == 28

    # Verify final evaluation artifacts.
    required_files = [
        "best_model_overall.joblib",
        "validation_regression_comparison.csv",
        "validation_classification_metrics.csv",
        "final_test_metrics.csv",
        "final_test_confusion_matrix.csv",
        "final_test_predictions.csv",
    ]

    for filename in required_files:
        assert os.path.isfile(
            os.path.join(out_dir, filename)
        )

    # Generate five prediction test cases.
    test_cases = generate_test_cases(
        df,
        n_samples=5,
        output_dir=out_dir,
    )

    assert len(test_cases) == 5

    assert {
        "Actual_SEE_Marks",
        "Predicted_SEE_Marks",
        "Absolute_Error",
    }.issubset(test_cases.columns)

    # Test the predictor using an Experiment C model.
    (
        X_train,
        X_val,
        X_test,
        y_train,
        y_val,
        y_test,
        _,
    ) = prepare_features_and_target(
        df,
        feature_set="C",
    )

    model_path = os.path.join(
        out_dir,
        "experiment_C__linear_regression_plus_random_forest.joblib",
    )

    predictor = AcademicPerformancePredictor(
        model_path=model_path
    )

    sample_features = X_test.iloc[0].to_dict()

    predicted_marks = predictor.predict_single(
        sample_features
    )

    assert 0.0 <= predicted_marks <= 50.0