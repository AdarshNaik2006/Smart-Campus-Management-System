from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from database.models import Department, Semester, StudentProfile, Subject
from services.attendance_service import get_student_attendance_summary
from services.marks_service import (
    evaluate_rule_based_student_support,
    get_academic_thresholds,
    get_student_marks_summary,
)
from services.security_utils import role_required

analytics_bp = Blueprint("analytics", __name__, url_prefix="/analytics")


@analytics_bp.route("/")
@login_required
@role_required("admin", "faculty")
def overview():
    dept_id = request.args.get("department_id", type=int)
    sem_id = request.args.get("semester_id", type=int)

    if current_user.is_faculty and current_user.faculty_profile:
        dept_id = current_user.faculty_profile.department_id

    stud_q = StudentProfile.query
    if dept_id:
        stud_q = stud_q.filter_by(department_id=dept_id)
    if sem_id:
        stud_q = stud_q.filter_by(semester_id=sem_id)
    students = stud_q.order_by(StudentProfile.roll_number).all()

    support_alerts = []
    dept_stats = {}
    subject_perf = {}

    for s in students:
        att = get_student_attendance_summary(s.id)
        marks = get_student_marks_summary(s.id)
        support = evaluate_rule_based_student_support(s.id)

        dcode = s.department.code
        if dcode not in dept_stats:
            dept_stats[dcode] = {"att": [], "marks": []}
        if att["overall"]["conducted"] > 0:
            dept_stats[dcode]["att"].append(att["overall"]["percentage"])
        if marks["total_max"] > 0 and marks["overall_percentage"] is not None:
            dept_stats[dcode]["marks"].append(marks["overall_percentage"])

        for sm in marks["subjects"]:
            if sm["percentage"] is None:
                continue
            scode = sm["subject"].code
            subject_perf.setdefault(scode, []).append(sm["percentage"])

        if support["needs_support"]:
            support_alerts.append({"student": s, "support": support})

    dept_labels = sorted(dept_stats.keys())
    dept_avg_att = [
        round(sum(dept_stats[d]["att"]) / len(dept_stats[d]["att"]), 2) if dept_stats[d]["att"] else 0.0
        for d in dept_labels
    ]
    dept_avg_marks = [
        round(sum(dept_stats[d]["marks"]) / len(dept_stats[d]["marks"]), 2) if dept_stats[d]["marks"] else 0.0
        for d in dept_labels
    ]

    subj_labels = sorted(subject_perf.keys())
    subj_avg_marks = []
    for k in subj_labels:
        numeric_scores = [v for v in subject_perf[k] if v is not None]
        subj_avg_marks.append(
            round(sum(numeric_scores) / len(numeric_scores), 2) if numeric_scores else 0.0
        )

    return render_template(
        "analytics/overview.html",
        thresholds=get_academic_thresholds(),
        total_evaluated=len(students),
        support_alerts=support_alerts,
        dept_labels=dept_labels,
        dept_avg_att=dept_avg_att,
        dept_avg_marks=dept_avg_marks,
        subj_labels=subj_labels,
        subj_avg_marks=subj_avg_marks,
        departments=(
            [current_user.faculty_profile.department]
            if current_user.is_faculty and current_user.faculty_profile
            else Department.query.filter_by(is_active=True).order_by(Department.code).all()
        ),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        filters={"department_id": dept_id, "semester_id": sem_id},
    )
