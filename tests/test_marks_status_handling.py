import pytest

from database.db import db
from database.models import Assessment, StudentMark, StudentProfile, User
from services.marks_service import get_student_marks_summary, save_assessment_marks


def test_special_status_is_visible_but_excluded_from_numeric_summary(app):
    with app.app_context():
        student = StudentProfile.query.filter_by(roll_number="CSE001").first()
        assessment1 = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        assessment2 = Assessment(
            name="IA-2",
            assessment_type_id=assessment1.assessment_type_id,
            subject_id=assessment1.subject_id,
            semester_id=assessment1.semester_id,
            academic_year_id=assessment1.academic_year_id,
            max_marks=assessment1.max_marks,
            passing_marks=assessment1.passing_marks,
            created_by=admin.id,
        )
        db.session.add(assessment2)
        db.session.commit()

        save_assessment_marks(
            assessment1.id, {student.id: (24.0, "Present")}, admin.id
        )
        save_assessment_marks(
            assessment2.id, {student.id: (0.0, "Absent", "AB")}, admin.id
        )

        summary = get_student_marks_summary(student.id)

        assert summary["total_obtained"] == 24.0
        assert summary["total_max"] == 30.0
        assert summary["overall_percentage"] == 80.0
        assert len(summary["records"]) == 2

        absent_record = next(
            record for record in summary["records"]
            if record["mark"].status_code == "AB"
        )
        assert absent_record["percentage"] is None


@pytest.mark.parametrize("invalid_score", [float("nan"), float("inf"), float("-inf")])
def test_save_assessment_marks_rejects_non_finite_values(app, invalid_score):
    with app.app_context():
        student = StudentProfile.query.filter_by(roll_number="CSE001").first()
        assessment = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        with pytest.raises(ValueError):
            save_assessment_marks(
                assessment.id, {student.id: (invalid_score, None)}, admin.id
            )

        assert StudentMark.query.filter_by(
            assessment_id=assessment.id, student_id=student.id
        ).first() is None


def test_save_assessment_marks_rejects_nonzero_score_with_special_status(app):
    with app.app_context():
        student = StudentProfile.query.filter_by(roll_number="CSE001").first()
        assessment = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        with pytest.raises(ValueError):
            save_assessment_marks(
                assessment.id, {student.id: (10.0, None, "AB")}, admin.id
            )


def test_save_assessment_marks_rolls_back_all_changes_on_validation_error(app):
    with app.app_context():
        student1 = StudentProfile.query.filter_by(roll_number="CSE001").first()
        student2 = StudentProfile.query.filter_by(roll_number="ECE001").first()
        assessment = Assessment.query.filter_by(name="IA-1").first()
        admin = User.query.filter_by(email="admin@test.edu").first()

        db.session.add_all([
            StudentMark(
                assessment_id=assessment.id,
                student_id=student1.id,
                marks_obtained=5.0,
                entered_by=admin.id,
            ),
            StudentMark(
                assessment_id=assessment.id,
                student_id=student2.id,
                marks_obtained=6.0,
                entered_by=admin.id,
            ),
        ])
        db.session.commit()

        with pytest.raises(ValueError):
            save_assessment_marks(
                assessment.id,
                {
                    student1.id: (20.0, "Updated"),
                    student2.id: (35.0, "Invalid"),
                },
                admin.id,
            )

        db.session.expire_all()

        mark1 = StudentMark.query.filter_by(
            assessment_id=assessment.id, student_id=student1.id
        ).first()
        mark2 = StudentMark.query.filter_by(
            assessment_id=assessment.id, student_id=student2.id
        ).first()

        assert mark1.marks_obtained == 5.0
        assert mark2.marks_obtained == 6.0
