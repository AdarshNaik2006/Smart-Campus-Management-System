import math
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

def save_assessment_marks(assessment_id: int, marks_by_student: dict, entered_by_user_id: int) -> int:
    """Validate and persist marks for an assessment."""

    assessment = db.session.get(Assessment, assessment_id)

    if not assessment:
        raise ValueError("Assessment not found.")

    if assessment.is_locked:
        raise ValueError("This assessment is locked and marks cannot be modified.")

    validated_entries = []

    # Validate every entry before modifying database records.
    for student_id, entry in marks_by_student.items():

        if len(entry) == 3:
            score, remarks, raw_status = entry
        else:
            score, remarks = entry
            raw_status = None

        status_code = raw_status.strip().upper() if raw_status else None

        if status_code and status_code not in {"AB", "IC", "W", "AU"}:
            raise ValueError(f"Unsupported special status code '{status_code}'.")

        try:
            score = float(score)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid marks value for student ID {student_id}.")

        if not math.isfinite(score):
            raise ValueError(f"Marks for student ID {student_id} must be a finite number.")

        if score < 0 or score > assessment.max_marks:
            raise ValueError(
                f"Marks for student ID {student_id} ({score}) must be between 0 and {assessment.max_marks}."
            )

        if status_code and score != 0:
            raise ValueError(
                f"Student ID {student_id}: numerical marks must be zero when a special status is selected."
            )

        validated_entries.append((student_id, score, remarks, status_code))

    # Save only after all entries pass validation.
    try:
        for student_id, score, remarks, status_code in validated_entries:

            existing = StudentMark.query.filter_by(
                assessment_id=assessment_id,
                student_id=student_id
            ).first()

            if existing:
                existing.marks_obtained = score
                existing.status_code = status_code
                existing.remarks = remarks
                existing.entered_by = entered_by_user_id

            else:
                db.session.add(
                    StudentMark(
                        assessment_id=assessment_id,
                        student_id=student_id,
                        marks_obtained=score,
                        status_code=status_code,
                        remarks=remarks,
                        entered_by=entered_by_user_id,
                    )
                )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return len(validated_entries)


def get_student_marks_summary(student_id: int) -> dict:
    """Compute numerical marks summaries while preserving special-status records."""

    student = db.session.get(StudentProfile, student_id)

    if not student:
        return {
            "subjects": [],
            "semester_progress": [],
            "total_obtained": 0.0,
            "total_max": 0.0,
            "overall_percentage": 0.0,
            "records": [],
            "low_subject_count": 0,
        }

    thresholds = get_academic_thresholds()
    special_status_codes = {"AB", "IC", "W", "AU"}

    marks_rows = (
        StudentMark.query.join(
            Assessment, StudentMark.assessment_id == Assessment.id
        )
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

        is_special = row.status_code in special_status_codes

        if is_special:
            pct = None
            is_low = False
        else:
            pct = (
                round((row.marks_obtained / assess.max_marks) * 100.0, 2)
                if assess.max_marks > 0
                else None
            )
            is_low = (
                pct is not None
                and pct < thresholds["low_marks_threshold"]
            )

        # Keep every record visible, including special statuses.
        detailed_records.append(
            {
                "mark": row,
                "assessment": assess,
                "subject": subj,
                "percentage": pct,
                "is_low": is_low,
                "status_code": row.status_code,
                "is_special_status": is_special,
            }
        )

        if sem:
            if sem.number not in semester_agg:
                semester_agg[sem.number] = {
                    "semester": sem,
                    "obtained": 0.0,
                    "max_marks": 0.0,
                }

        if subj.id not in subject_agg:
            subject_agg[subj.id] = {
                "subject": subj,
                "obtained": 0.0,
                "max_marks": 0.0,
                "assessments": [],
            }

        # Keep special-status assessments visible in the subject details.
        subject_agg[subj.id]["assessments"].append(
            {
                "name": assess.name,
                "type": (
                    assess.assessment_type.name
                    if assess.assessment_type else ""
                ),
                "obtained": None if is_special else row.marks_obtained,
                "max_marks": None if is_special else assess.max_marks,
                "percentage": pct,
                "status_code": row.status_code,
                "is_special_status": is_special,
            }
        )

        # Only ordinary numerical marks contribute to aggregates.
        if not is_special:
            if sem:
                semester_agg[sem.number]["obtained"] += row.marks_obtained
                semester_agg[sem.number]["max_marks"] += assess.max_marks

            subject_agg[subj.id]["obtained"] += row.marks_obtained
            subject_agg[subj.id]["max_marks"] += assess.max_marks

    subject_summaries = []
    total_obtained = 0.0
    total_max = 0.0
    low_subject_count = 0

    for item in sorted(
        subject_agg.values(),
        key=lambda x: x["subject"].code
    ):
        pct = (
            round((item["obtained"] / item["max_marks"]) * 100.0, 2)
            if item["max_marks"] > 0
            else None
        )

        is_low = (
            pct is not None
            and pct < thresholds["low_marks_threshold"]
        )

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

        s_pct = (
            round((s_item["obtained"] / s_item["max_marks"]) * 100.0, 2)
            if s_item["max_marks"] > 0
            else None
        )

        semester_progress.append(
            {
                "semester": s_item["semester"],
                "obtained": round(s_item["obtained"], 2),
                "max_marks": round(s_item["max_marks"], 2),
                "percentage": s_pct,
            }
        )

    overall_pct = (
        round((total_obtained / total_max) * 100.0, 2)
        if total_max > 0
        else 0.0
    )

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
