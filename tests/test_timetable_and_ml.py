import io
from datetime import time as dt_time
import openpyxl
import pandas as pd
from database.db import db
from database.models import (
    AcademicCalendar,
    Assessment,
    Department,
    Section,
    Semester,
    StudentProfile,
    Subject,
    Timetable,
    TimetableChangeRequest,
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


def test_ml_experiments_five_models_pipeline_smoke(tmp_path):
    # Create a small synthetic dataset matching UCI schema to verify ML code pipeline
    # (Never presented as real UCI accuracy results)
    n = 40
    df = pd.DataFrame({
        "school": ["GP" if i % 2 == 0 else "MS" for i in range(n)],
        "sex": ["F" if i % 3 == 0 else "M" for i in range(n)],
        "age": [15 + (i % 4) for i in range(n)],
        "studytime": [1 + (i % 4) for i in range(n)],
        "failures": [i % 3 for i in range(n)],
        "absences": [i % 10 for i in range(n)],
        "G1": [8 + (i % 10) for i in range(n)],
        "G2": [9 + (i % 10) for i in range(n)],
        "G3": [8 + (i % 11) for i in range(n)],
    })
    out_dir = str(tmp_path / "ml_out")
    results = evaluate_models_for_dataframe(df, output_dir=out_dir)

    assert set(results.keys()) == {"with_g1_g2", "without_g1_g2"}
    for tag in ("with_g1_g2", "without_g1_g2"):
        table = results[tag]["table"]
        assert len(table) == 5
        assert set(table["Model"]) == {
            "Linear Regression",
            "Decision Tree Regressor",
            "Random Forest Regressor",
            "Support Vector Regression",
            "K-Nearest Neighbors Regressor",
        }
        assert set(["MAE", "RMSE", "R2"]).issubset(table.columns)

    tc = generate_test_cases(df, include_g1_g2=False, n_samples=5, output_dir=out_dir)
    assert len(tc) == 5
    assert set(["Key_Features", "Actual_G3", "Predicted_G3", "Absolute_Error"]).issubset(tc.columns)

    predictor = AcademicPerformancePredictor(model_path=results["without_g1_g2"]["best_model_path"])
    sample_feat = df.drop(columns=["G1", "G2", "G3"]).iloc[0].to_dict()
    pred_val = predictor.predict_single(sample_feat)
    assert 0.0 <= pred_val <= 20.0
