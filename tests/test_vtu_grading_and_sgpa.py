from datetime import date
from types import SimpleNamespace
import pytest

from database.db import db
from database.models import (
    Assessment,
    AssessmentType,
    Department,
    FacultyProfile,
    FacultySubjectAssignment,
    Section,
    Semester,
    StudentEnrollment,
    StudentProfile,
    Subject,
)
from services.attendance_service import record_class_attendance
from services.marks_service import get_student_marks_summary, save_assessment_marks
from services.vtu_grading_service import (
    calculate_grade_point,
    calculate_ipcc_cie,
    calculate_legacy_practical_cie,
    calculate_practical_cie,
    calculate_regular_cie,
    calculate_sgpa,
    calculate_subject_grade,
    check_course_pass_status,
    evaluate_attendance_eligibility,
    evaluate_non_credit_course,
    get_student_vtu_grade_card,
    scale_see_marks,
)
from tests.conftest import login_as


def test_vtu_grade_point_boundaries_without_artificial_rounding():
    # Clause 22OB 6.1 & Correction H: preserve exact marks percentage (do not round 89.5% to 90%)
    assert calculate_grade_point(100) == ("O", 10)
    assert calculate_grade_point(90) == ("O", 10)
    assert calculate_grade_point(89.9) == ("A+", 9)
    assert calculate_grade_point(89.5) == ("A+", 9)
    assert calculate_grade_point(89) == ("A+", 9)
    assert calculate_grade_point(80) == ("A+", 9)
    assert calculate_grade_point(79.5) == ("A", 8)
    assert calculate_grade_point(70) == ("A", 8)
    assert calculate_grade_point(60) == ("B+", 7)
    assert calculate_grade_point(55) == ("B", 6)
    assert calculate_grade_point(50) == ("C", 5)
    assert calculate_grade_point(40) == ("P", 4)
    assert calculate_grade_point(39.9) == ("F", 0)
    assert calculate_grade_point(0) == ("F", 0)


def test_regular_and_one_credit_theory_rules_with_cie_dx():
    cie_ok = calculate_regular_cie(ia1=20, ia2=22, cca=22)
    assert cie_ok["iat"] == 21
    assert cie_ok["cca"] == 22
    assert cie_ok["total_cie"] == 43
    assert cie_ok["cie_eligible"] is True

    res_ok = check_course_pass_status("regular_theory", 3, cie_ok, see_raw=80, see_max=100)
    assert res_ok["see_scaled"] == 40
    assert res_ok["total_marks"] == 83
    assert res_ok["letter_grade"] == "A+"
    assert res_ok["grade_point"] == 9
    assert res_ok["is_passed"] is True

    # Exact minimum CIE boundary (IAT=10, CCA=10 -> Total CIE=20) is eligible for SEE
    cie_exact_min = calculate_regular_cie(ia1=10, ia2=10, cca=10)
    assert cie_exact_min["iat"] == 10
    assert cie_exact_min["cca"] == 10
    assert cie_exact_min["total_cie"] == 20
    assert cie_exact_min["cie_eligible"] is True
    res_min_pass = check_course_pass_status("regular_theory", 3, cie_exact_min, see_raw=40, see_max=100)
    assert res_min_pass["total_marks"] == 40
    assert res_min_pass["letter_grade"] == "P"
    assert res_min_pass["is_passed"] is True

    # Failing IA component (9/25 < 10/25) -> DX (ineligible for SEE, Clause 22OB 6.3(7)), even with high SEE
    cie_bad_ia = calculate_regular_cie(ia1=8, ia2=10, cca=25)
    assert cie_bad_ia["iat"] == 9
    assert cie_bad_ia["cie_eligible"] is False
    res_bad_ia = check_course_pass_status("regular_theory", 3, cie_bad_ia, see_raw=90, see_max=100)
    assert res_bad_ia["letter_grade"] == "DX"
    assert res_bad_ia["grade_point"] == 0
    assert any("CIE" in r for r in res_bad_ia["reasons"])

    # Failing CCA component (9/25 < 10/25) -> DX
    cie_bad_cca = calculate_regular_cie(ia1=20, ia2=20, cca=9)
    assert cie_bad_cca["cie_eligible"] is False
    res_bad_cca = check_course_pass_status("regular_theory", 3, cie_bad_cca, see_raw=80, see_max=100)
    assert res_bad_cca["letter_grade"] == "DX"

    # Eligible CIE (50) + failing SEE minimum (17/50 < 18/50) -> F (not DX)
    cie_max = calculate_regular_cie(ia1=25, ia2=25, cca=25)
    res_bad_see = check_course_pass_status("regular_theory", 3, cie_max, see_raw=34, see_max=100)
    assert res_bad_see["see_scaled"] == 17
    assert res_bad_see["letter_grade"] == "F"
    assert res_bad_see["in_sgpa_denominator"] is True

    # Eligible CIE (20) + eligible SEE (18/50) = 38/100 < 40/100 -> F (combined minimum)
    res_bad_comb = check_course_pass_status("regular_theory", 2, cie_exact_min, see_raw=36, see_max=100)
    assert res_bad_comb["total_marks"] == 38
    assert res_bad_comb["letter_grade"] == "F"
    assert res_bad_comb["in_sgpa_denominator"] is True

    # 1-credit theory course with 50-MCQ SEE (max 50)
    res_1cr = check_course_pass_status("regular_theory", 1, cie_ok, see_raw=40, see_max=50)
    assert res_1cr["see_scaled"] == 40
    assert res_1cr["total_marks"] == 83
    assert res_1cr["letter_grade"] == "A+"

    res_1cr_fail_see = check_course_pass_status("regular_theory", 1, cie_ok, see_raw=17, see_max=50)
    assert res_1cr_fail_see["letter_grade"] == "F"


def test_ipcc_individual_component_minimums_and_3credit_ipcc():
    # Exact individual minimums pass: Theory IA=6/15, CCA=4/10 -> 10/25; Prac Record=6/15, Test=4/10 -> 10/25; Total=20/50
    ipcc_min = calculate_ipcc_cie(ia1=10, ia2=10, theory_cca=4, practical_record=6, practical_test=4)
    assert ipcc_min["theory_ia"] == 6
    assert ipcc_min["theory_cca"] == 4
    assert ipcc_min["theory_cie"] == 10
    assert ipcc_min["practical_record"] == 6
    assert ipcc_min["practical_test"] == 4
    assert ipcc_min["practical_cie"] == 10
    assert ipcc_min["total_cie"] == 20
    assert ipcc_min["cie_eligible"] is True

    # Valid 4-credit IPCC pass
    ipcc_cie = calculate_ipcc_cie(ia1=20, ia2=20, theory_cca=8, practical_record=13, practical_test=8)
    assert ipcc_cie["theory_ia"] == 12
    assert ipcc_cie["theory_cie"] == 20
    assert ipcc_cie["practical_cie"] == 21
    assert ipcc_cie["total_cie"] == 41
    ipcc_res = check_course_pass_status("ipcc", 4, ipcc_cie, see_raw=70, see_max=100)
    assert ipcc_res["total_marks"] == 76
    assert ipcc_res["letter_grade"] == "A"
    assert ipcc_res["grade_point"] == 8

    # 3-credit integrated course explicitly following IPCC scheme (not determined by credit count alone)
    ipcc_3cr = check_course_pass_status("ipcc", 3, ipcc_cie, see_raw=70, see_max=100)
    assert ipcc_3cr["effective_credits"] == 3
    assert ipcc_3cr["letter_grade"] == "A"

    # Fail Theory IA (<6/15) even though Theory CCA=10 (total theory 15 >= 10) -> DX
    fail_th_ia = calculate_ipcc_cie(ia1=9, ia2=9, theory_cca=10, practical_record=15, practical_test=10)
    assert fail_th_ia["theory_ia"] == pytest.approx(5.4)
    assert fail_th_ia["theory_cie"] == pytest.approx(15.4)
    assert fail_th_ia["cie_eligible"] is False
    assert check_course_pass_status("ipcc", 4, fail_th_ia, see_raw=90, see_max=100)["letter_grade"] == "DX"

    # Fail Theory CCA (<4/10) even though Theory IA=15 (total theory 18 >= 10) -> DX
    fail_th_cca = calculate_ipcc_cie(ia1=25, ia2=25, theory_cca=3, practical_record=15, practical_test=10)
    assert fail_th_cca["cie_eligible"] is False
    assert check_course_pass_status("ipcc", 4, fail_th_cca, see_raw=90, see_max=100)["letter_grade"] == "DX"

    # Fail Practical Record (<6/15) even though Practical Test=10 (total practical 15 >= 10) -> DX
    fail_pr_rec = calculate_ipcc_cie(ia1=25, ia2=25, theory_cca=10, practical_record=5, practical_test=10)
    assert fail_pr_rec["cie_eligible"] is False
    assert check_course_pass_status("ipcc", 4, fail_pr_rec, see_raw=90, see_max=100)["letter_grade"] == "DX"

    # Fail Practical Test (<4/10) even though Practical Record=15 (total practical 18 >= 10) -> DX
    fail_pr_test = calculate_ipcc_cie(ia1=25, ia2=25, theory_cca=10, practical_record=15, practical_test=3)
    assert fail_pr_test["cie_eligible"] is False
    assert check_course_pass_status("ipcc", 4, fail_pr_test, see_raw=90, see_max=100)["letter_grade"] == "DX"

    # Eligible CIE failing SEE (<18/50) -> F
    assert check_course_pass_status("ipcc", 4, ipcc_cie, see_raw=34, see_max=100)["letter_grade"] == "F"


def test_standalone_practical_annexure_vi_60_40():
    # Annexure VI A6.1.3: CIE 50 = Record (30) + Practical Test (20), general CIE min 20/50
    prac_cie = calculate_practical_cie(practical_record=25, practical_test=16)
    assert prac_cie["practical_record"] == 25
    assert prac_cie["practical_test"] == 16
    assert prac_cie["total_cie"] == 41
    assert prac_cie["cie_eligible"] is True

    # SEE conducted for 100 scaled to 50
    prac_res_100 = check_course_pass_status("standalone_practical", 1, prac_cie, see_raw=76, see_max=100)
    assert prac_res_100["see_scaled"] == 38
    assert prac_res_100["total_marks"] == 79
    assert prac_res_100["letter_grade"] == "A"

    # Standalone practical CIE 19/50 (<20/50) -> DX even if SEE high
    prac_fail_cie = calculate_practical_cie(practical_record=12, practical_test=7)
    assert prac_fail_cie["cie_eligible"] is False
    assert check_course_pass_status("standalone_practical", 1, prac_fail_cie, see_raw=90, see_max=100)["letter_grade"] == "DX"

    # Standalone practical SEE < 18/50 -> F
    assert check_course_pass_status("standalone_practical", 1, prac_cie, see_raw=34, see_max=100)["letter_grade"] == "F"


def test_attendance_and_vc_condonation_clause_22ob_3_7():
    cie_ok = calculate_regular_cie(20, 20, 20)

    # 90% and exactly 85% -> eligible without condonation
    assert evaluate_attendance_eligibility(90.0, "regular_theory", False)["eligible"] is True
    assert evaluate_attendance_eligibility(85.0, "regular_theory", False)["eligible"] is True

    # 84% without condonation -> DX
    el_84 = evaluate_attendance_eligibility(84.0, "regular_theory", False)
    assert el_84["eligible"] is False
    res_84 = check_course_pass_status("regular_theory", 3, cie_ok, see_raw=80, see_max=100, attendance_percentage=84.0, condonation_approved=False)
    assert res_84["letter_grade"] == "DX"

    # 80% with VC condonation approved -> eligible; without approval -> DX
    res_80_cond = check_course_pass_status("regular_theory", 3, cie_ok, see_raw=80, see_max=100, attendance_percentage=80.0, condonation_approved=True)
    assert res_80_cond["letter_grade"] == "A+" and res_80_cond["is_passed"] is True
    res_80_no = check_course_pass_status("regular_theory", 3, cie_ok, see_raw=80, see_max=100, attendance_percentage=80.0, condonation_approved=False)
    assert res_80_no["letter_grade"] == "DX"

    # Exactly 75% with condonation approved -> eligible; without approval -> DX
    assert evaluate_attendance_eligibility(75.0, "regular_theory", True)["eligible"] is True
    assert evaluate_attendance_eligibility(75.0, "regular_theory", False)["eligible"] is False

    # Below 75% (74.9%) -> NOT condonable even if condonation_approved=True -> DX
    el_74 = evaluate_attendance_eligibility(74.9, "regular_theory", True)
    assert el_74["eligible"] is False
    res_74 = check_course_pass_status("regular_theory", 3, cie_ok, see_raw=90, see_max=100, attendance_percentage=74.9, condonation_approved=True)
    assert res_74["letter_grade"] == "DX"

    # Non-credit mandatory course uses 75% threshold directly
    assert evaluate_attendance_eligibility(75.0, "non_credit", False)["eligible"] is True
    assert evaluate_attendance_eligibility(74.9, "non_credit", False)["eligible"] is False


def test_courses_without_see_special_statuses_and_non_credit():
    # Clause 22OB 6.1(3): course without SEE (see_required=False) graded purely on CIE percentage
    cie_45 = calculate_regular_cie(ia1=22, ia2=23, cca=22.5)  # IAT=22.5 + CCA=22.5 = 45/50 = 90%
    res_no_see = check_course_pass_status("regular_theory", 2, cie_45, see_raw=None, see_required=False)
    assert res_no_see["letter_grade"] == "O"
    assert res_no_see["grade_point"] == 10
    assert res_no_see["percentage"] == 90.0
    assert res_no_see["in_sgpa_denominator"] is True

    # 89.5% CIE-only must be A+ (not rounded up to 90%)
    cie_44_75 = calculate_regular_cie(ia1=22.25, ia2=22.25, cca=22.5)  # 44.75 / 50 = 89.5%
    res_no_see_895 = check_course_pass_status("regular_theory", 2, cie_44_75, see_raw=None, see_required=False)
    assert res_no_see_895["percentage"] == 89.5
    assert res_no_see_895["letter_grade"] == "A+"

    # Standalone practical CIE-only (max 50)
    prac_cie = calculate_practical_cie(24, 16)  # 40/50 = 80%
    res_prac_no_see = check_course_pass_status("standalone_practical", 1, prac_cie, see_required=False)
    assert res_prac_no_see["letter_grade"] == "A+"

    # Course WITH SEE required but SEE missing -> PENDING (not F)
    pend = check_course_pass_status("regular_theory", 3, cie_45, see_raw=None, see_required=True)
    assert pend["letter_grade"] == "PENDING"
    assert pend["in_sgpa_denominator"] is False

    # Special statuses: AB (counted in denominator with 0 GP), IC/W/AU (excluded)
    ab_res = check_course_pass_status("regular_theory", 3, cie_45, special_status="AB")
    assert ab_res["letter_grade"] == "AB" and ab_res["grade_point"] == 0 and ab_res["in_sgpa_denominator"] is True

    ic_res = check_course_pass_status("regular_theory", 3, cie_45, special_status="IC")
    assert ic_res["letter_grade"] == "IC" and ic_res["in_sgpa_denominator"] is False

    w_res = check_course_pass_status("regular_theory", 3, cie_45, special_status="W")
    assert w_res["letter_grade"] == "W" and w_res["in_sgpa_denominator"] is False

    au_res = check_course_pass_status("non_credit", 0, cie_45, special_status="AU")
    assert au_res["letter_grade"] == "AU" and au_res["in_sgpa_denominator"] is False

    # Non-credit mandatory evaluation (Correction F): PP when activity_completed=True & attendance>=75%
    pp_res = evaluate_non_credit_course(attendance_percentage=80.0, activity_completed=True)
    assert pp_res["letter_grade"] == "PP" and pp_res["is_passed"] is True and pp_res["in_sgpa_denominator"] is False

    np_att = evaluate_non_credit_course(attendance_percentage=70.0, activity_completed=True)
    assert np_att["letter_grade"] == "NP" and np_att["is_passed"] is False

    np_act = evaluate_non_credit_course(attendance_percentage=90.0, activity_completed=False)
    assert np_act["letter_grade"] == "NP" and np_act["is_passed"] is False

    pend_nc = evaluate_non_credit_course(attendance_percentage=90.0, activity_completed=None)
    assert pend_nc["letter_grade"] == "PENDING"


def test_invalid_or_missing_component_marks():
    with pytest.raises(ValueError):
        calculate_regular_cie(26, 20, 20)
    with pytest.raises(ValueError):
        calculate_ipcc_cie(20, 20, 12, 10, 8)
    with pytest.raises(ValueError):
        calculate_ipcc_cie(20, 20, 8, 16, 8)
    with pytest.raises(ValueError):
        calculate_ipcc_cie(20, 20, 8, 10, 11)
    with pytest.raises(ValueError):
        calculate_practical_cie(31, 15)
    with pytest.raises(ValueError):
        calculate_practical_cie(15, 21)
    with pytest.raises(ValueError):
        scale_see_marks(105, 100)

    # Missing component marks returns PENDING rather than fabricating 0
    missing = calculate_subject_grade(
        evaluation_scheme="ipcc",
        credits=4,
        components={"ia1": (20, 25), "ia2": (20, 25), "cca": (8, 10), "practical_record": (12, 15)},  # practical_test missing
    )
    assert missing["letter_grade"] == "PENDING"
    assert any("practical_test" in r for r in missing["reasons"])


def test_sgpa_credit_weighting_provisional_and_dx_ambiguity_policy():
    courses = [
        {"subject_id": 1, "letter_grade": "A+", "in_sgpa_denominator": True, "effective_credits": 4, "grade_point": 9},
        {"subject_id": 1, "letter_grade": "A+", "in_sgpa_denominator": True, "effective_credits": 4, "grade_point": 9},  # duplicate IPCC
        {"subject_id": 2, "letter_grade": "A", "in_sgpa_denominator": True, "effective_credits": 3, "grade_point": 8},
        {"subject_id": 3, "letter_grade": "F", "in_sgpa_denominator": True, "effective_credits": 3, "grade_point": 0},
        {"subject_id": 4, "letter_grade": "AB", "in_sgpa_denominator": True, "effective_credits": 2, "grade_point": 0},
        {"subject_id": 5, "letter_grade": "PP", "in_sgpa_denominator": False, "effective_credits": 0, "grade_point": None},
        {"subject_id": 6, "letter_grade": "AU", "in_sgpa_denominator": False, "effective_credits": 0, "grade_point": None},
        {"subject_id": 7, "letter_grade": "DX", "in_sgpa_denominator": False, "effective_credits": 0, "dx_credits": 3, "credits": 3, "grade_point": 0},
    ]

    # Default policy: exclude DX from denominator (per 22OB 6.2 CGPA rule) and mark provisional
    sgpa_excl = calculate_sgpa(courses, include_dx_in_sgpa=False)
    # (4*9 + 3*8 + 3*0 + 2*0) / (4 + 3 + 3 + 2) = 60 / 12 = 5.00
    assert sgpa_excl["total_credits"] == 12
    assert sgpa_excl["total_credit_points"] == 60
    assert sgpa_excl["sgpa"] == 5.0
    assert sgpa_excl["has_dx_courses"] is True
    assert sgpa_excl["is_provisional"] is True

    # Alternative denominator check if DX registered credits are included as 0 GP
    sgpa_incl = calculate_sgpa(courses, include_dx_in_sgpa=True)
    # 60 / (12 + 3) = 4.00
    assert sgpa_incl["total_credits"] == 15
    assert sgpa_incl["sgpa"] == 4.0

    # IC or PENDING course triggers provisional flag
    pending_courses = [
        {"subject_id": 10, "letter_grade": "O", "in_sgpa_denominator": True, "effective_credits": 4, "grade_point": 10},
        {"subject_id": 11, "letter_grade": "IC", "in_sgpa_denominator": False, "effective_credits": 0, "grade_point": None},
    ]
    sgpa_pend = calculate_sgpa(pending_courses)
    assert sgpa_pend["sgpa"] == 10.0
    assert sgpa_pend["is_provisional"] is True
    assert sgpa_pend["provisional_reasons"]


def test_end_to_end_vtu_db_routes_and_grade_card_ui(client):
    cse = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    sec_a = Section.query.filter_by(name="A").first()
    fac = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    stud = StudentProfile.query.filter_by(roll_number="CSE001").first()

    # Admin creates 5 subjects: IPCC (4cr), Standalone Lab (1cr), Regular Theory w/ condoned 80% att (3cr),
    # CIE-only seminar w/o SEE (2cr), Non-Credit Mandatory (0cr)
    login_as(client, "admin@test.edu", "AdminPass123!")
    subjects_to_add = [
        ("CS502", "Computer Networks (IPCC)", "Theory", "ipcc", "4", "1"),
        ("CSL504", "Web Lab", "Lab", "standalone_practical", "1", "1"),
        ("CS503", "Theory of Computation", "Theory", "regular_theory", "3", "1"),
        ("CS506", "Technical Seminar (CIE Only)", "Theory", "regular_theory", "2", "0"),
        ("NCMC505", "NSS / Environmental Studies", "Theory", "non_credit", "0", "0"),
    ]
    for code, name, stype, scheme, creds, see_req in subjects_to_add:
        resp = client.post(
            "/admin/academics/subjects",
            data={
                "code": code,
                "name": name,
                "department_id": cse.id,
                "semester_id": sem5.id,
                "subject_type": stype,
                "evaluation_scheme": scheme,
                "credits": creds,
                "see_required": see_req,
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200

    ipcc_sub = Subject.query.filter_by(code="CS502").first()
    lab_sub = Subject.query.filter_by(code="CSL504").first()
    toc_sub = Subject.query.filter_by(code="CS503").first()
    sem_sub = Subject.query.filter_by(code="CS506").first()
    nc_sub = Subject.query.filter_by(code="NCMC505").first()
    assert ipcc_sub.evaluation_scheme == "ipcc"
    assert lab_sub.evaluation_scheme == "standalone_practical"
    assert sem_sub.see_required is False
    assert nc_sub.credits == 0 and nc_sub.see_required is False

    # Assign faculty and configure VC condonation (for CS503 at 80%) + NCMC activity completion (for NCMC505)
    for sub in (ipcc_sub, lab_sub, toc_sub, sem_sub, nc_sub):
        client.post(
            "/admin/academics/assign-faculty",
            data={"faculty_id": fac.id, "subject_id": sub.id, "section_id": sec_a.id},
            follow_redirects=True,
        )

    client.post(
        "/admin/academics/student-course-status",
        data={
            "student_id": stud.id,
            "subject_id": toc_sub.id,
            "attendance_condoned": "1",
            "condonation_remarks": "Medical certificate approved by VC",
        },
        follow_redirects=True,
    )
    client.post(
        "/admin/academics/student-course-status",
        data={
            "student_id": stud.id,
            "subject_id": nc_sub.id,
            "activity_completed": "1",
        },
        follow_redirects=True,
    )
    toc_enroll = StudentEnrollment.query.filter_by(student_id=stud.id, subject_id=toc_sub.id).first()
    nc_enroll = StudentEnrollment.query.filter_by(student_id=stud.id, subject_id=nc_sub.id).first()
    assert toc_enroll.attendance_condoned is True
    assert nc_enroll.activity_completed is True

    # Configure split VTU assessments
    ia_type = AssessmentType.query.filter_by(name="Internal Assessment").first()
    ass_type = AssessmentType.query.filter_by(name="Assignment").first()
    prac_type = AssessmentType.query.filter_by(name="Practical Assessment").first()
    see_type = AssessmentType.query.filter_by(name="Semester Examination").first()

    assessment_defs = [
        # IPCC (CS502)
        ("IPCC IA1", ia_type.id, ipcc_sub.id, "ia1", "25"),
        ("IPCC IA2", ia_type.id, ipcc_sub.id, "ia2", "25"),
        ("IPCC CCA", ass_type.id, ipcc_sub.id, "cca", "10"),
        ("IPCC Prac Record", prac_type.id, ipcc_sub.id, "practical_record", "15"),
        ("IPCC Prac Test", prac_type.id, ipcc_sub.id, "practical_test", "10"),
        ("IPCC SEE", see_type.id, ipcc_sub.id, "see", "100"),
        # Standalone Lab (CSL504 - Annexure VI 60:40)
        ("Lab Record", prac_type.id, lab_sub.id, "practical_record", "30"),
        ("Lab Test", prac_type.id, lab_sub.id, "practical_test", "20"),
        ("Lab SEE", see_type.id, lab_sub.id, "see", "100"),
        # Regular Theory (CS503 - 80% attendance with VC condonation -> eligible)
        ("TOC IA1", ia_type.id, toc_sub.id, "ia1", "25"),
        ("TOC IA2", ia_type.id, toc_sub.id, "ia2", "25"),
        ("TOC CCA", ass_type.id, toc_sub.id, "cca", "25"),
        ("TOC SEE", see_type.id, toc_sub.id, "see", "100"),
        # CIE-Only Seminar (CS506 - see_required=False)
        ("SEM IA1", ia_type.id, sem_sub.id, "ia1", "25"),
        ("SEM IA2", ia_type.id, sem_sub.id, "ia2", "25"),
        ("SEM CCA", ass_type.id, sem_sub.id, "cca", "25"),
    ]
    for aname, atype, sid, comp, max_m in assessment_defs:
        client.post(
            "/marks/admin",
            data={
                "action": "add_assessment",
                "name": aname,
                "assessment_type_id": atype,
                "subject_id": sid,
                "semester_id": sem5.id,
                "vtu_component": comp,
                "max_marks": max_m,
                "passing_marks": "0",
            },
            follow_redirects=True,
        )
    client.get("/logout", follow_redirects=True)

    # Record 80% attendance (4 Present, 1 Absent) for TOC (CS503) and NCMC (NCMC505)
    for day_num, status in enumerate(("Present", "Present", "Present", "Present", "Absent"), start=1):
        record_class_attendance(fac.id, fac.user_id, toc_sub.id, cse.id, sem5.id, sec_a.id, date(2026, 10, day_num), {stud.id: status})
        record_class_attendance(fac.id, fac.user_id, nc_sub.id, cse.id, sem5.id, sec_a.id, date(2026, 10, day_num), {stud.id: status})

    # Faculty enters marks
    login_as(client, "faculty@test.edu", "FacultyPass123!")
    marks_to_enter = {
        "IPCC IA1": "20",          # avg 20 -> 12/15
        "IPCC IA2": "20",
        "IPCC CCA": "8",           # theory CIE 20/25
        "IPCC Prac Record": "13",  # >= 6
        "IPCC Prac Test": "8",     # >= 4 -> prac CIE = 21/25 -> CIE = 41/50
        "IPCC SEE": "80",          # 40/50 -> total 81 -> A+ (9)
        "Lab Record": "26",
        "Lab Test": "16",          # CIE 42/50
        "Lab SEE": "80",           # scaled 40/50 -> total 82 -> A+ (9)
        "TOC IA1": "20",
        "TOC IA2": "20",
        "TOC CCA": "20",           # CIE 40/50
        "TOC SEE": "80",           # scaled 40/50 -> total 80 -> A+ (9), eligible via VC condonation
        "SEM IA1": "23",
        "SEM IA2": "23",
        "SEM CCA": "22",           # CIE = 45/50 = 90% -> O (10) without SEE!
    }
    for aname, val in marks_to_enter.items():
        assess = Assessment.query.filter_by(name=aname).first()
        client.post(
            "/marks/faculty",
            data={"assessment_id": assess.id, f"marks_{stud.id}": val},
            follow_redirects=True,
        )
    client.get("/logout", follow_redirects=True)

    # Expected SGPA:
    # CS502 (4 cr, A+ = 9) -> 36
    # CSL504 (1 cr, A+ = 9) -> 9
    # CS503 (3 cr, A+ = 9, VC condoned) -> 27
    # CS506 (2 cr, O = 10, CIE-only) -> 20
    # NCMC505 (0 cr, PP) -> excluded
    # Total = 92 / 10 = 9.20
    login_as(client, "student1@test.edu", "StudentPass123!")
    grade_resp = client.get("/marks/student")
    assert grade_resp.status_code == 200
    assert b"VTU 2022 Scheme Grade Card" in grade_resp.data
    assert b"SGPA: 9.20" in grade_resp.data
    assert b"Registered Credits (SGPA): 10" in grade_resp.data
    assert b"condoned with approval" in grade_resp.data
    assert b"PP" in grade_resp.data

    dash_resp = client.get("/student/dashboard")
    assert dash_resp.status_code == 200
    assert b"9.20" in dash_resp.data


@pytest.mark.parametrize("bad_num", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_values_rejected_across_grading_and_routes(client, bad_num):
    with pytest.raises(ValueError):
        calculate_regular_cie(bad_num, 20, 20)
    with pytest.raises(ValueError):
        calculate_ipcc_cie(20, 20, 8, bad_num, 8)
    with pytest.raises(ValueError):
        calculate_practical_cie(bad_num, 15)
    with pytest.raises(ValueError):
        calculate_legacy_practical_cie(40, bad_num)
    with pytest.raises(ValueError):
        scale_see_marks(bad_num, 100)
    with pytest.raises(ValueError):
        calculate_grade_point(bad_num)
    with pytest.raises(ValueError):
        evaluate_attendance_eligibility(bad_num)

    cie_ok = calculate_regular_cie(20, 20, 20)
    with pytest.raises(ValueError):
        check_course_pass_status("regular_theory", 3, cie_ok, see_raw=bad_num, see_max=100)
    with pytest.raises(ValueError):
        calculate_sgpa([{"subject_id": 1, "in_sgpa_denominator": True, "effective_credits": bad_num, "grade_point": 8}])
    with pytest.raises(ValueError):
        calculate_sgpa([{"subject_id": 1, "in_sgpa_denominator": True, "effective_credits": 3, "grade_point": bad_num}])

    # Admin routes also reject NaN/Inf max_marks
    cse = Department.query.filter_by(code="CSE").first()
    cs501 = Subject.query.filter_by(code="CS501").first()
    ia_type = AssessmentType.query.first()
    login_as(client, "admin@test.edu", "AdminPass123!")
    resp = client.post(
        "/marks/admin",
        data={
            "action": "add_assessment",
            "name": "Bad Infinite Assess",
            "assessment_type_id": ia_type.id,
            "subject_id": cs501.id,
            "semester_id": cs501.semester_id,
            "max_marks": str(bad_num),
            "passing_marks": "0",
        },
        follow_redirects=True,
    )
    assert b"finite" in resp.data
    assert Assessment.query.filter_by(name="Bad Infinite Assess").first() is None


def test_invalid_attendance_percentages_credits_and_grade_points():
    for bad_pct in (-0.1, 100.1, True, False):
        with pytest.raises(ValueError):
            evaluate_attendance_eligibility(bad_pct)
        with pytest.raises(ValueError):
            calculate_grade_point(bad_pct)

    cie_ok = calculate_regular_cie(20, 20, 20)
    for bad_cr in (-1, 1.5, True):
        with pytest.raises(ValueError):
            check_course_pass_status("regular_theory", bad_cr, cie_ok, see_raw=70)
    with pytest.raises(ValueError):
        check_course_pass_status("regular_theory", 3, cie_ok, special_status="BADCODE")
    with pytest.raises(ValueError):
        calculate_sgpa([{"subject_id": 1, "in_sgpa_denominator": True, "effective_credits": 3, "grade_point": 11}])
    with pytest.raises(ValueError):
        calculate_sgpa([{"subject_id": 1, "in_sgpa_denominator": True, "effective_credits": -3, "grade_point": 8}])


def test_special_status_ab_on_cie_vs_see_and_conflicting_statuses(client):
    cse = Department.query.filter_by(code="CSE").first()
    sem5 = Semester.query.filter_by(number=5).first()
    sec_a = Section.query.filter_by(name="A").first()
    fac = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    stud = StudentProfile.query.filter_by(roll_number="CSE001").first()

    # Create 4 subjects to test:
    # 1) CS510: AB on IA1 ONLY -> counted as 0 in IA1, rest graded normally (A grade)
    # 2) CS511: AB on SEE -> course-level AB (0 GP, in SGPA denominator)
    # 3) CS512: conflicting statuses (W on IA1, IC on SEE) -> deterministic IC provisional
    # 4) CS513: AU on IA1 + AB on SEE + split CCA assessments -> deterministic AU (overrides AB)
    subs = [
        Subject(code="CS510", name="AB on IA1 Course", department_id=cse.id, semester_id=sem5.id, credits=3, evaluation_scheme="regular_theory"),
        Subject(code="CS511", name="AB on SEE Course", department_id=cse.id, semester_id=sem5.id, credits=3, evaluation_scheme="regular_theory"),
        Subject(code="CS512", name="Conflict W vs IC", department_id=cse.id, semester_id=sem5.id, credits=3, evaluation_scheme="regular_theory"),
        Subject(code="CS513", name="Audit vs SEE AB", department_id=cse.id, semester_id=sem5.id, credits=2, evaluation_scheme="regular_theory"),
    ]
    db.session.add_all(subs)
    db.session.flush()
    for s in subs:
        db.session.add(
            FacultySubjectAssignment(
                faculty_id=fac.id,
                subject_id=s.id,
                department_id=cse.id,
                semester_id=sem5.id,
                section_id=sec_a.id,
                is_active=True,
            )
        )

    ia_type = AssessmentType.query.filter_by(name="Internal Assessment").first()
    ass_type = AssessmentType.query.filter_by(name="Assignment").first()
    see_type = AssessmentType.query.filter_by(name="Semester Examination").first()

    def mk_assess(name, atype, subj, comp, max_m):
        a = Assessment(
            name=name,
            assessment_type_id=atype.id,
            subject_id=subj.id,
            semester_id=sem5.id,
            max_marks=max_m,
            vtu_component=comp,
            created_by=fac.user_id,
        )
        db.session.add(a)
        db.session.flush()
        return a

    # CS510: IA1=AB (0/25), IA2=24/25 -> IAT=12 >= 10; CCA split into Quiz (10/10) + Assign (12/15) = 22/25; SEE=80/100 (40/50) -> 74 -> A (8)
    a510_ia1 = mk_assess("510 IA1", ia_type, subs[0], "ia1", 25)
    a510_ia2 = mk_assess("510 IA2", ia_type, subs[0], "ia2", 25)
    a510_cca1 = mk_assess("510 CCA Quiz", ass_type, subs[0], "cca", 10)
    a510_cca2 = mk_assess("510 CCA Assign", ass_type, subs[0], "cca", 15)
    a510_see = mk_assess("510 SEE", see_type, subs[0], "see", 100)

    # CS511: CIE eligible + AB on SEE -> AB (0 GP, counted in denominator)
    a511_ia1 = mk_assess("511 IA1", ia_type, subs[1], "ia1", 25)
    a511_ia2 = mk_assess("511 IA2", ia_type, subs[1], "ia2", 25)
    a511_cca = mk_assess("511 CCA", ass_type, subs[1], "cca", 25)
    a511_see = mk_assess("511 SEE", see_type, subs[1], "see", 100)

    # CS512: Conflicting W on IA1 and IC on SEE -> IC
    a512_ia1 = mk_assess("512 IA1", ia_type, subs[2], "ia1", 25)
    a512_see = mk_assess("512 SEE", see_type, subs[2], "see", 100)

    # CS513: AU on IA1 + AB on SEE -> AU (overrides SEE-AB, excluded)
    a513_ia1 = mk_assess("513 IA1", ia_type, subs[3], "ia1", 25)
    a513_see = mk_assess("513 SEE", see_type, subs[3], "see", 100)
    db.session.commit()

    save_assessment_marks(a510_ia1.id, {stud.id: (0.0, "Missed IA1", "AB")}, fac.user_id)
    save_assessment_marks(a510_ia2.id, {stud.id: (24.0, None)}, fac.user_id)
    save_assessment_marks(a510_cca1.id, {stud.id: (10.0, None)}, fac.user_id)
    save_assessment_marks(a510_cca2.id, {stud.id: (12.0, None)}, fac.user_id)
    save_assessment_marks(a510_see.id, {stud.id: (80.0, None)}, fac.user_id)

    save_assessment_marks(a511_ia1.id, {stud.id: (20.0, None)}, fac.user_id)
    save_assessment_marks(a511_ia2.id, {stud.id: (20.0, None)}, fac.user_id)
    save_assessment_marks(a511_cca.id, {stud.id: (20.0, None)}, fac.user_id)
    save_assessment_marks(a511_see.id, {stud.id: (0.0, "Absent SEE", "AB")}, fac.user_id)

    save_assessment_marks(a512_ia1.id, {stud.id: (0.0, "Withdrawn?", "W")}, fac.user_id)
    save_assessment_marks(a512_see.id, {stud.id: (0.0, "Incomplete?", "IC")}, fac.user_id)

    save_assessment_marks(a513_ia1.id, {stud.id: (0.0, "Audit", "AU")}, fac.user_id)
    save_assessment_marks(a513_see.id, {stud.id: (0.0, "No SEE", "AB")}, fac.user_id)

    card = get_student_vtu_grade_card(stud.id, semester_id=sem5.id)
    by_code = {c["subject"].code: c for c in card["semesters"][0]["courses"]}

    # CS510: NOT overwritten by AB! IAT=(0+24)/2=12, CCA=22, CIE=34, SEE=40 -> 74 -> A (8)
    assert by_code["CS510"]["letter_grade"] == "A"
    assert by_code["CS510"]["grade_point"] == 8
    assert by_code["CS510"]["total_cie"] == 34.0
    assert any("Absent in 510 IA1" in r for r in by_code["CS510"]["reasons"])

    # CS511: AB on SEE -> AB (0 GP, in SGPA denominator)
    assert by_code["CS511"]["letter_grade"] == "AB"
    assert by_code["CS511"]["grade_point"] == 0
    assert by_code["CS511"]["in_sgpa_denominator"] is True

    # CS512: Conflicting W & IC -> deterministic IC (provisional, excluded)
    assert by_code["CS512"]["letter_grade"] == "IC"
    assert by_code["CS512"]["in_sgpa_denominator"] is False
    assert any("Conflicting special statuses" in r for r in by_code["CS512"]["reasons"])

    # CS513: AU overrides AB -> AU (excluded)
    assert by_code["CS513"]["letter_grade"] == "AU"
    assert by_code["CS513"]["in_sgpa_denominator"] is False

    # SGPA = (3*8 + 3*0) / (3 + 3) = 4.00, provisional due to IC
    sgpa = card["semesters"][0]["sgpa_summary"]
    assert sgpa["total_credits"] == 6
    assert sgpa["sgpa"] == 4.0
    assert sgpa["is_provisional"] is True

    # Existing marks summary remains compatible (excludes special-status records from numeric totals)
    summary = get_student_marks_summary(stud.id)
    assert summary["total_obtained"] == 186.0  # 24+10+12+80 + 20+20+20 = 186


def test_legacy_practical_cie_handling(client):
    # 1. Standalone practical with legacy practical_cie -> evaluated without inventing 60:40 split
    leg_stand = calculate_subject_grade(
        evaluation_scheme="standalone_practical",
        credits=1,
        components={"practical_cie": (40, 50), "see": (76, 100)},
    )
    assert leg_stand["total_cie"] == 40.0
    assert leg_stand["cie_details"]["practical_record"] is None
    assert leg_stand["cie_details"]["practical_test"] is None
    assert leg_stand["letter_grade"] == "A"
    assert any("legacy combined practical_cie" in r for r in leg_stand["reasons"])

    # Legacy standalone practical failing < 20/50 -> DX
    leg_stand_fail = calculate_subject_grade(
        evaluation_scheme="standalone_practical",
        credits=1,
        components={"practical_cie": (19, 50), "see": (90, 100)},
    )
    assert leg_stand_fail["letter_grade"] == "DX"

    # 2. IPCC with legacy practical_cie -> does NOT invent 6/15 + 4/10 split; stays PENDING with clear explanation
    leg_ipcc = calculate_subject_grade(
        evaluation_scheme="ipcc",
        credits=4,
        components={"ia1": (20, 25), "ia2": (20, 25), "cca": (8, 10), "practical_cie": (20, 25), "see": (80, 100)},
    )
    assert leg_ipcc["letter_grade"] == "PENDING"
    assert leg_ipcc["is_provisional"] is True
    assert any("cannot be evaluated for IPCC" in r for r in leg_ipcc["reasons"])


def test_zero_eligible_sgpa_credits_and_dashboard_semester_selection(client, monkeypatch):
    # Zero eligible credits -> sgpa is None (not 0.00); genuine all-F/AB -> 0.00
    no_elig = calculate_sgpa([
        {"subject_id": 1, "letter_grade": "PP", "in_sgpa_denominator": False, "effective_credits": 0, "grade_point": None},
        {"subject_id": 2, "letter_grade": "PENDING", "in_sgpa_denominator": False, "effective_credits": 0, "grade_point": None},
    ])
    assert no_elig["total_credits"] == 0
    assert no_elig["sgpa"] is None
    assert no_elig["is_provisional"] is True

    all_fail = calculate_sgpa([
        {"subject_id": 1, "letter_grade": "F", "in_sgpa_denominator": True, "effective_credits": 4, "grade_point": 0},
        {"subject_id": 2, "letter_grade": "AB", "in_sgpa_denominator": True, "effective_credits": 3, "grade_point": 0},
    ])
    assert all_fail["total_credits"] == 7
    assert all_fail["sgpa"] == 0.0

    # End-to-end: Student in Sem 5 has completed Sem 3 marks (SGPA 10.00) AND only PENDING marks in Sem 5
    cse = Department.query.filter_by(code="CSE").first()
    sem3 = Semester.query.filter_by(number=3).first()
    sem5 = Semester.query.filter_by(number=5).first()
    fac = FacultyProfile.query.filter_by(employee_id="FAC001").first()
    stud = StudentProfile.query.filter_by(roll_number="CSE001").first()

    old_sub = Subject(code="CS301", name="Older Sem 3 Course", department_id=cse.id, semester_id=sem3.id, credits=4, evaluation_scheme="regular_theory")
    cur_sub = Subject(code="CS599", name="Current Sem 5 Pending", department_id=cse.id, semester_id=sem5.id, credits=3, evaluation_scheme="regular_theory")
    db.session.add_all([old_sub, cur_sub])
    db.session.flush()

    ia_type = AssessmentType.query.filter_by(name="Internal Assessment").first()
    ass_type = AssessmentType.query.filter_by(name="Assignment").first()
    see_type = AssessmentType.query.filter_by(name="Semester Examination").first()

    for name, atype, max_m, comp, val in (
        ("301 IA1", ia_type, 25, "ia1", 25.0),
        ("301 IA2", ia_type, 25, "ia2", 25.0),
        ("301 CCA", ass_type, 25, "cca", 25.0),
        ("301 SEE", see_type, 100, "see", 95.0),
    ):
        a = Assessment(name=name, assessment_type_id=atype.id, subject_id=old_sub.id, semester_id=sem3.id, max_marks=max_m, vtu_component=comp, created_by=fac.user_id)
        db.session.add(a)
        db.session.flush()
        save_assessment_marks(a.id, {stud.id: (val, None)}, fac.user_id)

    # Current semester (Sem 5) has CIE only -> PENDING, 0 eligible SGPA credits
    cur_ia1 = Assessment(name="599 IA1", assessment_type_id=ia_type.id, subject_id=cur_sub.id, semester_id=sem5.id, max_marks=25, vtu_component="ia1", created_by=fac.user_id)
    db.session.add(cur_ia1)
    db.session.flush()
    save_assessment_marks(cur_ia1.id, {stud.id: (20.0, None)}, fac.user_id)
    db.session.commit()

    login_as(client, "student1@test.edu", "StudentPass123!")

    # /marks/student renders both Sem 3 (SGPA 10.00) and Sem 5 (Unavailable) without Jinja crash
    marks_resp = client.get("/marks/student")
    assert marks_resp.status_code == 200
    assert b"SGPA: 10.00" in marks_resp.data
    assert b"SGPA: Unavailable (No eligible credits)" in marks_resp.data

    # /student/dashboard MUST NOT leak Sem 3's 10.00 SGPA as current SGPA or display 0.00
    dash_resp = client.get("/student/dashboard")
    assert dash_resp.status_code == 200
    assert b"10.00" not in dash_resp.data
    assert b"0.00" not in dash_resp.data
    assert b"(SGPA N/A)" in dash_resp.data

    # Missing semester_id on student profile must not crash or fall back to older Sem 3 SGPA
    from database.models import User as UserModel
    detached_profile = SimpleNamespace(
        id=stud.id,
        roll_number=stud.roll_number,
        department_id=stud.department_id,
        department=stud.department,
        semester_id=None,
        semester=None,
        section_id=stud.section_id,
        section=stud.section,
    )
    monkeypatch.setattr(UserModel, "student_profile", property(lambda self: detached_profile))
    missing_sem_dash = client.get("/student/dashboard")
    assert missing_sem_dash.status_code == 200
    assert b"Semester N/A" in missing_sem_dash.data
    assert b"10.00" not in missing_sem_dash.data
