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