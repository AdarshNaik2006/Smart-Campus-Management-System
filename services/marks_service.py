from database.db import db
from database.models import (
    Assessment,
    InstitutionSettings,
    StudentMark,
    StudentProfile,
    Subject,
)
from services.attendance_service import get_student_attendance_summary


def get_academic_thresholds() -> dict:
    settings = InstitutionSettings.query.first()
    if not settings:
        return {
            "attendance_threshold": 75.0,
            "low_marks_threshold": 40.0,
            "low_subjects_threshold": 2,
        }
    return {
        "attendance_threshold": float(settings.attendance_threshold),
        "low_marks_threshold": float(settings.low_marks_threshold),
        "low_subjects_threshold": int(settings.low_subjects_threshold),
    }


def save_assessment_marks(assessment_id: int, marks_by_student: dict[int, tuple[float, str]], entered_by_user_id: int) -> int:
    """Validate and persist marks for an assessment.

    Rejects updates when assessment is locked or marks are outside [0, max_marks].
    """
    assessment = db.session.get(Assessment, assessment_id)
    if not assessment:
        raise ValueError("Assessment not found.")
    if assessment.is_locked:
        raise ValueError("This assessment is locked and marks cannot be modified.")

    saved = 0
    for student_id, (score, remarks) in marks_by_student.items():
        if score < 0 or score > assessment.max_marks:
            raise ValueError(
                f"Marks for student ID {student_id} ({score}) must be between 0 and {assessment.max_marks}."
            )

        existing = StudentMark.query.filter_by(
            assessment_id=assessment_id, student_id=student_id
        ).first()
        if existing:
            existing.marks_obtained = score
            existing.remarks = remarks
            existing.entered_by = entered_by_user_id
        else:
            db.session.add(
                StudentMark(
                    assessment_id=assessment_id,
                    student_id=student_id,
                    marks_obtained=score,
                    remarks=remarks,
                    entered_by=entered_by_user_id,
                )
            )
        saved += 1

    db.session.commit()
    return saved


def get_student_marks_summary(student_id: int) -> dict:
    """Compute subject-wise marks, semester progress, totals, and percentages for a student."""
    student = db.session.get(StudentProfile, student_id)
    if not student:
        return {"subjects": [], "semester_progress": [], "total_obtained": 0.0, "total_max": 0.0, "overall_percentage": 0.0, "records": [], "low_subject_count": 0}

    thresholds = get_academic_thresholds()
    marks_rows = (
        StudentMark.query.join(Assessment, StudentMark.assessment_id == Assessment.id)
        .filter(StudentMark.student_id == student_id)
        .order_by(Assessment.subject_id, Assessment.id)
        .all()
    )

    subject_agg = {}
    semester_agg = {}
    detailed_records = []

    for row in marks_rows:
        assess = row.assessment
        subj = assess.subject
        sem = assess.semester
        pct = round((row.marks_obtained / assess.max_marks) * 100.0, 2) if assess.max_marks > 0 else 0.0
        detailed_records.append(
            {
                "mark": row,
                "assessment": assess,
                "subject": subj,
                "percentage": pct,
                "is_low": pct < thresholds["low_marks_threshold"],
            }
        )
        if sem:
            if sem.number not in semester_agg:
                semester_agg[sem.number] = {"semester": sem, "obtained": 0.0, "max_marks": 0.0}
            semester_agg[sem.number]["obtained"] += row.marks_obtained
            semester_agg[sem.number]["max_marks"] += assess.max_marks
        if subj.id not in subject_agg:
            subject_agg[subj.id] = {
                "subject": subj,
                "obtained": 0.0,
                "max_marks": 0.0,
                "assessments": [],
            }
        subject_agg[subj.id]["obtained"] += row.marks_obtained
        subject_agg[subj.id]["max_marks"] += assess.max_marks
        subject_agg[subj.id]["assessments"].append(
            {
                "name": assess.name,
                "type": assess.assessment_type.name if assess.assessment_type else "",
                "obtained": row.marks_obtained,
                "max_marks": assess.max_marks,
                "percentage": pct,
            }
        )

    subject_summaries = []
    total_obtained = 0.0
    total_max = 0.0
    low_subject_count = 0

    for item in sorted(subject_agg.values(), key=lambda x: x["subject"].code):
        pct = round((item["obtained"] / item["max_marks"]) * 100.0, 2) if item["max_marks"] > 0 else 0.0
        is_low = item["max_marks"] > 0 and pct < thresholds["low_marks_threshold"]
        if is_low:
            low_subject_count += 1
        total_obtained += item["obtained"]
        total_max += item["max_marks"]
        subject_summaries.append(
            {
                "subject": item["subject"],
                "obtained": round(item["obtained"], 2),
                "max_marks": round(item["max_marks"], 2),
                "percentage": pct,
                "is_low": is_low,
                "assessments": item["assessments"],
            }
        )

    semester_progress = []
    for sem_num in sorted(semester_agg.keys()):
        s_item = semester_agg[sem_num]
        s_pct = round((s_item["obtained"] / s_item["max_marks"]) * 100.0, 2) if s_item["max_marks"] > 0 else 0.0
        semester_progress.append(
            {
                "semester": s_item["semester"],
                "obtained": round(s_item["obtained"], 2),
                "max_marks": round(s_item["max_marks"], 2),
                "percentage": s_pct,
            }
        )

    overall_pct = round((total_obtained / total_max) * 100.0, 2) if total_max > 0 else 0.0
    return {
        "subjects": subject_summaries,
        "semester_progress": semester_progress,
        "records": detailed_records,
        "total_obtained": round(total_obtained, 2),
        "total_max": round(total_max, 2),
        "overall_percentage": overall_pct,
        "low_subject_count": low_subject_count,
        "thresholds": thresholds,
    }


def evaluate_rule_based_student_support(student_id: int) -> dict:
    """Evaluate configurable rule-based academic support alerts for a student.

    Explicitly rule-based (deterministic thresholds), NOT AI predictions.
    """
    thresholds = get_academic_thresholds()
    att = get_student_attendance_summary(student_id)
    marks = get_student_marks_summary(student_id)

    reasons = []
    if att["overall"]["conducted"] > 0 and att["overall"]["percentage"] < thresholds["attendance_threshold"]:
        reasons.append(
            f"Overall attendance ({att['overall']['percentage']:.1f}%) is below {thresholds['attendance_threshold']:.0f}%."
        )

    shortage_subjects = [s["subject"].code for s in att["subjects"] if s["is_shortage"]]
    if shortage_subjects:
        reasons.append(f"Attendance shortage in: {', '.join(shortage_subjects)}.")

    if marks["total_max"] > 0 and marks["overall_percentage"] < thresholds["low_marks_threshold"]:
        reasons.append(
            f"Overall marks ({marks['overall_percentage']:.1f}%) are below {thresholds['low_marks_threshold']:.0f}%."
        )

    if marks["low_subject_count"] >= thresholds["low_subjects_threshold"]:
        reasons.append(
            f"Low performance (<{thresholds['low_marks_threshold']:.0f}%) in {marks['low_subject_count']} subjects "
            f"(threshold: {thresholds['low_subjects_threshold']})."
        )

    return {
        "needs_support": len(reasons) > 0,
        "reasons": reasons,
        "attendance_percentage": att["overall"]["percentage"],
        "marks_percentage": marks["overall_percentage"],
        "low_subject_count": marks["low_subject_count"],
        "rule_label": "Rule-Based Academic Alert",
    }
