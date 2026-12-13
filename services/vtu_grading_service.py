"""VTU 2022 Scheme Academic Grading & SGPA Calculation Service.

Implements official VTU B.E./B.Tech. 2022 Regulations and Revised CIE/SEE
Circular (VTU/BGM/Aca/BoS/2023/1335, dated 13 June 2023):
- Attendance & Condonation: Clause 22OB 3.7 (85% normal; 75-84.99% only with approval; 75% non-credit)
- CIE & SEE: Clause 22OB 4.2, 4.3, and Revised Circular (13 June 2023)
- Standalone Practical CIE (60:40 = 30 record + 20 test): Annexure VI Clause A6.1.3
- Courses without SEE: Clause 22OB 6.1(3) (`see_required=False`)
- Grades & Special Statuses: Clause 22OB 6.1, 6.2, 6.3(7) (CIE failure -> DX)
- SGPA & Provisional Status: Clause 22OB 6.6 & Annexure I
"""

import math
from typing import Optional

from database.db import db
from database.models import (
    Assessment,
    Semester,
    StudentEnrollment,
    StudentMark,
    StudentProfile,
)
from services.attendance_service import get_student_subject_attendance


EVALUATION_SCHEMES = {
    "regular_theory": "Regular Theory / Elective",
    "ipcc": "Integrated Professional Core Course (IPCC)",
    "standalone_practical": "Standalone Practical / Lab",
    "non_credit": "Non-Credit Mandatory / Audit",
}

VTU_COMPONENTS = {
    "ia1": "IA Test 1 (25)",
    "ia2": "IA Test 2 (25)",
    "cca": "CCA / Theory CCA (25 or 10)",
    "practical_record": "Practical Record / Experiments (15 IPCC / 30 Lab)",
    "practical_test": "Practical Internal Test (10 IPCC / 20 Lab)",
    "practical_cie": "Practical CIE (Combined / Legacy)",
    "see": "Semester End Examination (SEE)",
}

SPECIAL_STATUS_CODES = {"AB", "IC", "W", "AU"}

# Clause 22OB 3.7 thresholds
NORMAL_ATTENDANCE_THRESHOLD = 85.0
CONDONABLE_MIN_ATTENDANCE = 75.0
NON_CREDIT_ATTENDANCE_THRESHOLD = 75.0

# Clause 22OB 6.1 absolute grade scale
GRADE_SCALE = [
    (90.0, "O", 10),
    (80.0, "A+", 9),
    (70.0, "A", 8),
    (60.0, "B+", 7),
    (55.0, "B", 6),
    (50.0, "C", 5),
    (40.0, "P", 4),
    (0.0, "F", 0),
]


def _validate_finite_float(value, label: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{label} must be a finite number.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite number.") from exc
    if not math.isfinite(num):
        raise ValueError(f"{label} must be a finite number (NaN/Infinity rejected).")
    return num


def _validate_credits(value, label: str = "Credits") -> int:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{label} must be a non-negative integer.")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{label} ({value}) must be a non-negative integer.")
        ival = int(value)
    elif isinstance(value, int):
        ival = value
    else:
        raise ValueError(f"{label} must be a non-negative integer.")
    if ival < 0:
        raise ValueError(f"{label} ({ival}) cannot be negative.")
    return ival


def _validate_grade_point(value, label: str = "Grade point") -> int:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{label} must be an integer between 0 and 10.")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{label} ({value}) must be an integer between 0 and 10.")
        ival = int(value)
    elif isinstance(value, int):
        ival = value
    else:
        raise ValueError(f"{label} must be an integer between 0 and 10.")
    if ival < 0 or ival > 10:
        raise ValueError(f"{label} ({ival}) must be between 0 and 10.")
    return ival


def _validate_component_mark(value: float, max_marks: float, label: str) -> tuple[float, float]:
    val = _validate_finite_float(value, f"{label} marks")
    mx = _validate_finite_float(max_marks, f"{label} maximum marks")
    if mx <= 0:
        raise ValueError(f"{label} maximum marks must be positive.")
    if val < 0 or val > mx:
        raise ValueError(f"{label} marks ({val}) must be between 0 and {mx}.")
    return val, mx


def calculate_regular_cie(
    ia1: float,
    ia2: float,
    cca: float,
    ia1_max: float = 25.0,
    ia2_max: float = 25.0,
    cca_max: float = 25.0,
) -> dict:
    """Calculate CIE for Regular Theory / 1-Credit Theory courses (out of 50).

    - IAT: average(IA1, IA2) scaled to 25 (min 10/25).
    - CCA: scaled to 25 (min 10/25).
    - Total CIE = IAT + CCA out of 50 (min 20/50).
    Preserves floating-point precision without premature integer rounding.
    """
    ia1, ia1_max = _validate_component_mark(ia1, ia1_max, "IA1")
    ia2, ia2_max = _validate_component_mark(ia2, ia2_max, "IA2")
    cca, cca_max = _validate_component_mark(cca, cca_max, "CCA")

    ia1_25 = (ia1 / ia1_max) * 25.0
    ia2_25 = (ia2 / ia2_max) * 25.0
    iat = (ia1_25 + ia2_25) / 2.0
    cca_25 = (cca / cca_max) * 25.0
    total_cie = iat + cca_25

    failed_components = []
    if iat < 10.0:
        failed_components.append(f"IAT component {iat:.2f}/25 < 10")
    if cca_25 < 10.0:
        failed_components.append(f"CCA component {cca_25:.2f}/25 < 10")
    if total_cie < 20.0:
        failed_components.append(f"Total CIE {total_cie:.2f}/50 < 20")

    return {
        "scheme": "regular_theory",
        "iat": round(iat, 2),
        "iat_max": 25,
        "cca": round(cca_25, 2),
        "cca_max": 25,
        "theory_cie": round(total_cie, 2),
        "practical_cie": None,
        "total_cie": round(total_cie, 2),
        "_total_cie_exact": total_cie,
        "cie_max": 50,
        "cie_eligible": len(failed_components) == 0,
        "failed_components": failed_components,
    }


def calculate_ipcc_cie(
    ia1: float,
    ia2: float,
    theory_cca: float,
    practical_record: float,
    practical_test: float,
    ia1_max: float = 25.0,
    ia2_max: float = 25.0,
    cca_max: float = 10.0,
    record_max: float = 15.0,
    test_max: float = 10.0,
) -> dict:
    """Calculate CIE for IPCC courses (4-credit or 3-credit integrated) per Revised Circular.

    Theory (25):
    - Theory IA: average(IA1, IA2) scaled to 15 (min 6/15).
    - Theory CCA: max 10 (min 4/10).
    - Total Theory CIE: max 25 (min 10/25).
    Practical (25):
    - Practical records/experiments: max 15 (min 6/15).
    - Practical test: max 10 (min 4/10).
    - Total Practical CIE: max 25 (min 10/25).
    Overall CIE: max 50 (min 20/50).
    """
    ia1, ia1_max = _validate_component_mark(ia1, ia1_max, "IA1")
    ia2, ia2_max = _validate_component_mark(ia2, ia2_max, "IA2")
    theory_cca, cca_max = _validate_component_mark(theory_cca, cca_max, "Theory CCA")
    practical_record, record_max = _validate_component_mark(practical_record, record_max, "Practical Record")
    practical_test, test_max = _validate_component_mark(practical_test, test_max, "Practical Test")

    ia1_25 = (ia1 / ia1_max) * 25.0
    ia2_25 = (ia2 / ia2_max) * 25.0
    ia_avg_25 = (ia1_25 + ia2_25) / 2.0
    theory_ia = ia_avg_25 * (15.0 / 25.0)
    theory_cca_10 = (theory_cca / cca_max) * 10.0
    theory_cie = theory_ia + theory_cca_10

    practical_record_15 = (practical_record / record_max) * 15.0
    practical_test_10 = (practical_test / test_max) * 10.0
    practical_cie = practical_record_15 + practical_test_10
    total_cie = theory_cie + practical_cie

    failed_components = []
    if theory_ia < 6.0:
        failed_components.append(f"Theory IA {theory_ia:.2f}/15 < 6")
    if theory_cca_10 < 4.0:
        failed_components.append(f"Theory CCA {theory_cca_10:.2f}/10 < 4")
    if theory_cie < 10.0:
        failed_components.append(f"Total Theory CIE {theory_cie:.2f}/25 < 10")
    if practical_record_15 < 6.0:
        failed_components.append(f"Practical Record {practical_record_15:.2f}/15 < 6")
    if practical_test_10 < 4.0:
        failed_components.append(f"Practical Test {practical_test_10:.2f}/10 < 4")
    if practical_cie < 10.0:
        failed_components.append(f"Total Practical CIE {practical_cie:.2f}/25 < 10")
    if total_cie < 20.0:
        failed_components.append(f"Total CIE {total_cie:.2f}/50 < 20")

    return {
        "scheme": "ipcc",
        "theory_ia": round(theory_ia, 2),
        "theory_ia_max": 15,
        "theory_cca": round(theory_cca_10, 2),
        "theory_cca_max": 10,
        "theory_cie": round(theory_cie, 2),
        "theory_cie_max": 25,
        "practical_record": round(practical_record_15, 2),
        "practical_record_max": 15,
        "practical_test": round(practical_test_10, 2),
        "practical_test_max": 10,
        "practical_cie": round(practical_cie, 2),
        "practical_cie_max": 25,
        "total_cie": round(total_cie, 2),
        "_total_cie_exact": total_cie,
        "cie_max": 50,
        "cie_eligible": len(failed_components) == 0,
        "failed_components": failed_components,
    }


def calculate_practical_cie(
    practical_record: float,
    practical_test: float,
    record_max: float = 30.0,
    test_max: float = 20.0,
) -> dict:
    """Calculate CIE for Standalone Practical courses per Annexure VI Clause A6.1.3.

    - Record / journal component: max 30 (60%).
    - Internal practical test: max 20 (40%).
    - Total CIE: max 50 (general CIE minimum 40% = 20/50).
    """
    practical_record, record_max = _validate_component_mark(practical_record, record_max, "Practical Record")
    practical_test, test_max = _validate_component_mark(practical_test, test_max, "Practical Test")

    record_30 = (practical_record / record_max) * 30.0
    test_20 = (practical_test / test_max) * 20.0
    total_cie = record_30 + test_20

    failed_components = []
    if total_cie < 20.0:
        failed_components.append(f"Practical CIE {total_cie:.2f}/50 < 20")

    return {
        "scheme": "standalone_practical",
        "theory_cie": None,
        "practical_record": round(record_30, 2),
        "practical_record_max": 30,
        "practical_test": round(test_20, 2),
        "practical_test_max": 20,
        "practical_cie": round(total_cie, 2),
        "practical_cie_max": 50,
        "total_cie": round(total_cie, 2),
        "_total_cie_exact": total_cie,
        "cie_max": 50,
        "cie_eligible": len(failed_components) == 0,
        "failed_components": failed_components,
        "legacy_combined_cie": False,
    }


def calculate_legacy_practical_cie(
    practical_cie: float,
    practical_max: float = 50.0,
) -> dict:
    """Evaluate standalone practical CIE from a legacy combined `practical_cie` assessment.

    Preserves unsplit legacy standalone practical records without inventing 60:40 split marks
    (leaves `practical_record` and `practical_test` as `None`) while enforcing the 40% (20/50)
    general CIE minimum.
    """
    practical_cie, practical_max = _validate_component_mark(practical_cie, practical_max, "Practical CIE")
    total_cie = (practical_cie / practical_max) * 50.0

    failed_components = []
    if total_cie < 20.0:
        failed_components.append(f"Practical CIE {total_cie:.2f}/50 < 20")

    return {
        "scheme": "standalone_practical",
        "theory_cie": None,
        "practical_record": None,
        "practical_record_max": 30,
        "practical_test": None,
        "practical_test_max": 20,
        "practical_cie": round(total_cie, 2),
        "practical_cie_max": 50,
        "total_cie": round(total_cie, 2),
        "_total_cie_exact": total_cie,
        "cie_max": 50,
        "cie_eligible": len(failed_components) == 0,
        "failed_components": failed_components,
        "legacy_combined_cie": True,
    }


def scale_see_marks(see_raw: float, see_max: float = 100.0) -> float:
    """Scale SEE marks (100 -> 50, or 50 -> 50 for 1-credit MCQ) preserving precision."""
    see_raw, see_max = _validate_component_mark(see_raw, see_max, "SEE")
    return (see_raw / see_max) * 50.0


def calculate_grade_point(percentage: float) -> tuple[str, int]:
    """Map exact VTU 2022 percentage (0-100) to (Letter Grade, Grade Point).

    Does not round 89.5% up to 90% (Clause 22OB 6.1).
    """
    pct = _validate_finite_float(percentage, "Grade percentage")
    if pct < 0.0 or pct > 100.0:
        raise ValueError(f"Grade percentage ({pct}) must be between 0 and 100.")
    for threshold, letter, gp in GRADE_SCALE:
        if pct >= threshold:
            return letter, gp
    return "F", 0


def evaluate_attendance_eligibility(
    attendance_percentage: Optional[float],
    evaluation_scheme: str = "regular_theory",
    condonation_approved: bool = False,
) -> dict:
    """Evaluate attendance eligibility per Clause 22OB 3.7.

    - Ordinary courses: >=85% eligible; 75% to <85% eligible ONLY if condonation_approved=True; <75% ineligible.
    - Non-credit mandatory courses: >=75% eligible; <75% ineligible.
    - If attendance_percentage is None (not yet conducted), treated as not yet detained.
    """
    if attendance_percentage is None:
        return {"eligible": True, "condoned": False, "reason": None}

    attendance_percentage = _validate_finite_float(attendance_percentage, "Attendance percentage")
    if attendance_percentage < 0 or attendance_percentage > 100:
        raise ValueError(f"Attendance percentage ({attendance_percentage}) must be between 0 and 100.")

    if evaluation_scheme == "non_credit":
        if attendance_percentage >= NON_CREDIT_ATTENDANCE_THRESHOLD:
            return {"eligible": True, "condoned": False, "reason": None}
        return {
            "eligible": False,
            "condoned": False,
            "reason": f"Non-credit attendance {attendance_percentage:.1f}% < 75%",
        }

    if attendance_percentage >= NORMAL_ATTENDANCE_THRESHOLD:
        return {"eligible": True, "condoned": False, "reason": None}

    if attendance_percentage >= CONDONABLE_MIN_ATTENDANCE:
        if condonation_approved:
            return {
                "eligible": True,
                "condoned": True,
                "reason": f"Attendance {attendance_percentage:.1f}% (75-85%) condoned with approval",
            }
        return {
            "eligible": False,
            "condoned": False,
            "reason": f"Attendance {attendance_percentage:.1f}% < 85% without approved condonation (DX)",
        }

    return {
        "eligible": False,
        "condoned": False,
        "reason": f"Attendance {attendance_percentage:.1f}% < 75% (below condonable limit, DX)",
    }


def evaluate_non_credit_course(
    attendance_percentage: Optional[float] = None,
    activity_completed: Optional[bool] = None,
    cie_result: Optional[dict] = None,
    special_status: Optional[str] = None,
) -> dict:
    """Evaluate Non-Credit Mandatory / Audit course separately from credit-bearing CIE+SEE formula."""
    status_norm = special_status.strip().upper() if special_status else None

    if status_norm == "AU":
        return {
            "letter_grade": "AU",
            "grade_point": None,
            "is_passed": True,
            "in_sgpa_denominator": False,
            "is_provisional": False,
            "effective_credits": 0,
            "total_cie": cie_result["total_cie"] if cie_result else None,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["Audit course completed satisfactorily (AU)"],
        }
    if status_norm in ("IC", "W"):
        return {
            "letter_grade": status_norm,
            "grade_point": None,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "is_provisional": True,
            "effective_credits": 0,
            "total_cie": cie_result["total_cie"] if cie_result else None,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": [f"Non-credit course status: {status_norm}"],
        }

    att_eval = evaluate_attendance_eligibility(attendance_percentage, evaluation_scheme="non_credit")
    reasons = []
    if not att_eval["eligible"]:
        reasons.append(att_eval["reason"])
    if cie_result is not None and not cie_result["cie_eligible"]:
        reasons.extend(cie_result["failed_components"])

    if reasons or activity_completed is False:
        if activity_completed is False:
            reasons.append("Specified non-credit activities not completed")
        return {
            "letter_grade": "NP",
            "grade_point": None,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "is_provisional": False,
            "effective_credits": 0,
            "total_cie": cie_result["total_cie"] if cie_result else None,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": reasons,
        }

    if activity_completed is True:
        return {
            "letter_grade": "PP",
            "grade_point": None,
            "is_passed": True,
            "in_sgpa_denominator": False,
            "is_provisional": False,
            "effective_credits": 0,
            "total_cie": cie_result["total_cie"] if cie_result else None,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["Passed Non-Credit Mandatory Course (PP)"],
        }

    return {
        "letter_grade": "PENDING",
        "grade_point": None,
        "is_passed": False,
        "in_sgpa_denominator": False,
        "is_provisional": True,
        "effective_credits": 0,
        "total_cie": cie_result["total_cie"] if cie_result else None,
        "see_scaled": None,
        "total_marks": None,
        "percentage": None,
        "reasons": ["Awaiting non-credit activity completion confirmation"],
    }


def check_course_pass_status(
    evaluation_scheme: str,
    credits: int,
    cie_result: Optional[dict],
    see_raw: Optional[float] = None,
    see_max: float = 100.0,
    attendance_percentage: Optional[float] = None,
    condonation_approved: bool = False,
    special_status: Optional[str] = None,
    see_required: bool = True,
    activity_completed: Optional[bool] = None,
) -> dict:
    """Evaluate complete VTU 2022 pass/fail, special grade, and SGPA eligibility for a course."""
    credits = _validate_credits(credits, "Course credits")
    status_norm = special_status.strip().upper() if special_status else None
    if status_norm and status_norm not in SPECIAL_STATUS_CODES:
        raise ValueError(f"Unsupported special status '{special_status}'.")
    if see_raw is not None:
        _validate_component_mark(see_raw, see_max, "SEE")

    # Non-credit courses use dedicated completion logic (Correction F)
    if evaluation_scheme == "non_credit" or credits == 0:
        return evaluate_non_credit_course(
            attendance_percentage=attendance_percentage,
            activity_completed=activity_completed,
            cie_result=cie_result,
            special_status=status_norm,
        )

    total_cie_display = cie_result["total_cie"] if cie_result else None
    total_cie_exact = cie_result.get("_total_cie_exact", total_cie_display) if cie_result else None
    cie_max = cie_result["cie_max"] if cie_result else 50.0
    cie_eligible = cie_result["cie_eligible"] if cie_result else False
    reasons = list(cie_result["failed_components"]) if cie_result else []

    # 1. Explicit administrative statuses W, IC, AU take precedence
    if status_norm == "W":
        return {
            "letter_grade": "W",
            "grade_point": None,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "is_provisional": True,
            "effective_credits": 0,
            "total_cie": total_cie_display,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["Course withdrawn (W)"],
        }

    if status_norm == "IC":
        return {
            "letter_grade": "IC",
            "grade_point": None,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "is_provisional": True,
            "effective_credits": 0,
            "total_cie": total_cie_display,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["Incomplete (IC)"],
        }

    if status_norm == "AU":
        return {
            "letter_grade": "AU",
            "grade_point": None,
            "is_passed": True,
            "in_sgpa_denominator": False,
            "is_provisional": False,
            "effective_credits": 0,
            "total_cie": total_cie_display,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["Audit course satisfactory (AU)"],
        }

    # 2. Attendance eligibility check per Clause 22OB 3.7 (Correction D)
    att_eval = evaluate_attendance_eligibility(
        attendance_percentage=attendance_percentage,
        evaluation_scheme=evaluation_scheme,
        condonation_approved=condonation_approved,
    )
    if not att_eval["eligible"]:
        return {
            "letter_grade": "DX",
            "grade_point": 0,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "dx_credits": credits,
            "is_provisional": True,
            "effective_credits": 0,
            "total_cie": total_cie_display,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": [att_eval["reason"]],
        }

    # 3. Missing CIE data
    if cie_result is None:
        return {
            "letter_grade": "PENDING",
            "grade_point": None,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "is_provisional": True,
            "effective_credits": 0,
            "total_cie": None,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["CIE components incomplete"],
        }

    # 4. CIE failure -> DX (Not eligible for SEE) per Clause 22OB 6.3(7) (Correction C)
    if not cie_eligible:
        return {
            "letter_grade": "DX",
            "grade_point": 0,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "dx_credits": credits,
            "is_provisional": True,
            "effective_credits": 0,
            "total_cie": total_cie_display,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["Ineligible for SEE due to CIE failure (DX): " + "; ".join(reasons)],
        }

    # 5. Courses without SEE per Clause 22OB 6.1(3) (Correction G)
    if not see_required:
        pct = (total_cie_exact / cie_max) * 100.0
        letter, gp = calculate_grade_point(pct)
        passed = gp >= 4
        cie_only_reasons = ["Evaluated on CIE only (Clause 22OB 6.1(3))"]
        if att_eval["condoned"]:
            cie_only_reasons = [att_eval["reason"]]
        if cie_result.get("legacy_combined_cie"):
            cie_only_reasons.append("Evaluated using legacy combined practical_cie (60:40 split not recorded)")
        return {
            "letter_grade": letter,
            "grade_point": gp,
            "is_passed": passed,
            "in_sgpa_denominator": True,
            "is_provisional": False,
            "effective_credits": credits,
            "total_cie": total_cie_display,
            "see_scaled": None,
            "total_marks": total_cie_display,
            "percentage": round(pct, 2),
            "reasons": cie_only_reasons,
        }

    # 6. Absent for SEE -> AB (Absent(F), 0 GP, included in SGPA denominator)
    if status_norm == "AB":
        return {
            "letter_grade": "AB",
            "grade_point": 0,
            "is_passed": False,
            "in_sgpa_denominator": True,
            "is_provisional": False,
            "effective_credits": credits,
            "total_cie": total_cie_display,
            "see_scaled": 0.0,
            "total_marks": total_cie_display,
            "percentage": round(total_cie_exact, 2),
            "reasons": ["Absent for Semester End Examination (AB)"],
        }

    # 7. SEE required but not yet recorded -> PENDING (provisional)
    if see_raw is None:
        return {
            "letter_grade": "PENDING",
            "grade_point": None,
            "is_passed": False,
            "in_sgpa_denominator": False,
            "is_provisional": True,
            "effective_credits": 0,
            "total_cie": total_cie_display,
            "see_scaled": None,
            "total_marks": None,
            "percentage": None,
            "reasons": ["Awaiting SEE marks"],
        }

    # 8. Full CIE + SEE evaluation (preserving precision)
    see_scaled_exact = scale_see_marks(see_raw, see_max)
    total_exact = total_cie_exact + see_scaled_exact
    max_total = cie_max + 50.0
    percentage_exact = (total_exact / max_total) * 100.0

    fail_notes = []
    if see_scaled_exact < 18.0:
        fail_notes.append(f"SEE {see_scaled_exact:.2f}/50 < 18")
    if total_exact < 40.0:
        fail_notes.append(f"Combined Total {total_exact:.2f}/100 < 40")

    passed = see_scaled_exact >= 18.0 and total_exact >= 40.0
    if not passed:
        return {
            "letter_grade": "F",
            "grade_point": 0,
            "is_passed": False,
            "in_sgpa_denominator": True,
            "is_provisional": False,
            "effective_credits": credits,
            "total_cie": total_cie_display,
            "see_scaled": round(see_scaled_exact, 2),
            "total_marks": round(total_exact, 2),
            "percentage": round(percentage_exact, 2),
            "reasons": fail_notes,
        }

    letter, gp = calculate_grade_point(percentage_exact)
    pass_notes = [att_eval["reason"]] if att_eval.get("condoned") else []
    if cie_result.get("legacy_combined_cie"):
        pass_notes.append("Evaluated using legacy combined practical_cie (60:40 split not recorded)")
    return {
        "letter_grade": letter,
        "grade_point": gp,
        "is_passed": True,
        "in_sgpa_denominator": True,
        "is_provisional": False,
        "effective_credits": credits,
        "total_cie": total_cie_display,
        "see_scaled": round(see_scaled_exact, 2),
        "total_marks": round(total_exact, 2),
        "percentage": round(percentage_exact, 2),
        "reasons": pass_notes,
    }


def calculate_subject_grade(
    evaluation_scheme: str,
    credits: int,
    components: dict,
    attendance_percentage: Optional[float] = None,
    condonation_approved: bool = False,
    special_status: Optional[str] = None,
    see_required: bool = True,
    activity_completed: Optional[bool] = None,
) -> dict:
    """Compute complete CIE, SEE, letter grade, grade point, and pass status for one subject."""
    cie_result = None
    diagnostic_reasons = []

    if evaluation_scheme in ("regular_theory", "non_credit"):
        required = ("ia1", "ia2", "cca")
        if all(k in components for k in required):
            cie_result = calculate_regular_cie(
                ia1=components["ia1"][0],
                ia2=components["ia2"][0],
                cca=components["cca"][0],
                ia1_max=components["ia1"][1],
                ia2_max=components["ia2"][1],
                cca_max=components["cca"][1],
            )
        else:
            for k in required:
                if k in components:
                    _validate_component_mark(components[k][0], components[k][1], k.upper())
            missing = [k for k in required if k not in components]
            if len(missing) < len(required):
                diagnostic_reasons.append(f"CIE components incomplete (missing: {', '.join(missing)})")
    elif evaluation_scheme == "ipcc":
        required = ("ia1", "ia2", "cca", "practical_record", "practical_test")
        if all(k in components for k in required):
            cie_result = calculate_ipcc_cie(
                ia1=components["ia1"][0],
                ia2=components["ia2"][0],
                theory_cca=components["cca"][0],
                practical_record=components["practical_record"][0],
                practical_test=components["practical_test"][0],
                ia1_max=components["ia1"][1],
                ia2_max=components["ia2"][1],
                cca_max=components["cca"][1],
                record_max=components["practical_record"][1],
                test_max=components["practical_test"][1],
            )
            if "practical_cie" in components:
                diagnostic_reasons.append(
                    "Legacy combined practical_cie ignored because separate practical_record and practical_test are recorded"
                )
        else:
            for k in required:
                if k in components:
                    _validate_component_mark(components[k][0], components[k][1], k)
            if "practical_cie" in components:
                leg_val, leg_max = _validate_component_mark(
                    components["practical_cie"][0],
                    components["practical_cie"][1],
                    "Practical CIE",
                )
                diagnostic_reasons.append(
                    f"Legacy combined practical_cie ({leg_val:.2f}/{leg_max:.2f}) cannot be evaluated for IPCC without separate Practical Record (>=6/15) and Practical Test (>=4/10) marks"
                )
            else:
                missing = [k for k in required if k not in components]
                if len(missing) < len(required):
                    diagnostic_reasons.append(f"CIE components incomplete (missing: {', '.join(missing)})")
    elif evaluation_scheme == "standalone_practical":
        required = ("practical_record", "practical_test")
        if all(k in components for k in required):
            cie_result = calculate_practical_cie(
                practical_record=components["practical_record"][0],
                practical_test=components["practical_test"][0],
                record_max=components["practical_record"][1],
                test_max=components["practical_test"][1],
            )
            if "practical_cie" in components:
                diagnostic_reasons.append(
                    "Legacy combined practical_cie ignored because separate practical_record and practical_test are recorded"
                )
        elif "practical_cie" in components:
            cie_result = calculate_legacy_practical_cie(
                practical_cie=components["practical_cie"][0],
                practical_max=components["practical_cie"][1],
            )
        else:
            for k in required:
                if k in components:
                    _validate_component_mark(components[k][0], components[k][1], k)
            missing = [k for k in required if k not in components]
            if len(missing) < len(required):
                diagnostic_reasons.append(f"CIE components incomplete (missing: {', '.join(missing)})")
    else:
        raise ValueError(f"Unsupported evaluation scheme: {evaluation_scheme}")

    see_entry = components.get("see")
    see_raw = see_entry[0] if see_entry else None
    see_max = see_entry[1] if see_entry else 100.0

    status = check_course_pass_status(
        evaluation_scheme=evaluation_scheme,
        credits=credits,
        cie_result=cie_result,
        see_raw=see_raw,
        see_max=see_max,
        attendance_percentage=attendance_percentage,
        condonation_approved=condonation_approved,
        special_status=special_status,
        see_required=see_required,
        activity_completed=activity_completed,
    )
    if diagnostic_reasons:
        if status["letter_grade"] == "PENDING" and status["reasons"] == ["CIE components incomplete"]:
            status["reasons"] = diagnostic_reasons
        else:
            status["reasons"] = list(dict.fromkeys(status["reasons"] + diagnostic_reasons))
    status["cie_details"] = cie_result
    return status


def calculate_sgpa(course_results: list[dict], include_dx_in_sgpa: bool = False) -> dict:
    """Compute credit-weighted SGPA rounded to 2 decimal places (Clause 22OB 6.6).

    - Each `subject_id` (including IPCC) is counted at most once.
    - F and AB carry 0 grade points and are included in the SGPA denominator.
    - Non-credit (PP/NP), AU, IC, W, and PENDING are excluded from the denominator.
    - DX ambiguity: Clause 22OB 6.2 explicitly excludes DX credits from CGPA and bars SEE;
      by default (`include_dx_in_sgpa=False`), DX is excluded from active SGPA denominator
      and flags `is_provisional=True`. Passing `include_dx_in_sgpa=True` includes DX
      credits with 0 grade points in the denominator if required by an institution's policy.
    - Returns `sgpa: None` when no eligible credits exist in the denominator (instead of 0.00).
    """
    seen_subjects = set()
    total_credit_points = 0
    total_credits = 0
    counted_courses = 0
    provisional_reasons = []
    has_dx = False

    for item in course_results:
        subj_id = item.get("subject_id")
        if subj_id is not None:
            if subj_id in seen_subjects:
                continue
            seen_subjects.add(subj_id)

        if item.get("effective_credits") is not None:
            _validate_credits(item.get("effective_credits"), "Effective credits")
        if item.get("grade_point") is not None:
            _validate_grade_point(item.get("grade_point"), "Grade point")
        raw_dx_credits = item.get("dx_credits", item.get("credits"))
        if raw_dx_credits is not None:
            _validate_credits(raw_dx_credits, "Registered credits")

        letter = item.get("letter_grade")
        if letter in ("PENDING", "IC", "W"):
            provisional_reasons.append(f"{letter} course present")
        elif letter == "DX":
            has_dx = True
            provisional_reasons.append("DX course present (excluded from SGPA under default 22OB 6.2 policy)")
            if include_dx_in_sgpa:
                dx_cr = _validate_credits(item.get("dx_credits", item.get("credits", 0)), "DX credits")
                if dx_cr > 0:
                    total_credits += dx_cr
                    counted_courses += 1
            continue

        if not item.get("in_sgpa_denominator"):
            continue
        eff_credits = _validate_credits(item.get("effective_credits", 0), "Effective credits")
        gp_raw = item.get("grade_point")
        if eff_credits <= 0:
            continue
        if gp_raw is None:
            raise ValueError("Eligible course in SGPA denominator is missing a grade point.")
        gp = _validate_grade_point(gp_raw, "Grade point")

        total_credits += eff_credits
        total_credit_points += eff_credits * gp
        counted_courses += 1

    sgpa = round(total_credit_points / total_credits, 2) if total_credits > 0 else None
    is_provisional = len(provisional_reasons) > 0
    return {
        "sgpa": sgpa,
        "total_credits": total_credits,
        "total_credit_points": total_credit_points,
        "counted_courses": counted_courses,
        "is_provisional": is_provisional,
        "has_dx_courses": has_dx,
        "provisional_reasons": list(dict.fromkeys(provisional_reasons)),
    }


def _infer_vtu_component(assessment: Assessment) -> Optional[str]:
    """Resolve explicit VTU component tag or infer safely from standard naming."""
    if assessment.vtu_component in VTU_COMPONENTS:
        return assessment.vtu_component
    name_low = (assessment.name or "").strip().lower()
    type_low = (assessment.assessment_type.name if assessment.assessment_type else "").strip().lower()

    if name_low in ("ia1", "ia-1", "ia 1", "internal assessment 1", "test 1"):
        return "ia1"
    if name_low in ("ia2", "ia-2", "ia 2", "internal assessment 2", "test 2"):
        return "ia2"
    if name_low in ("cca", "theory cca", "continuous assessment"):
        return "cca"
    if "record" in name_low or "journal" in name_low:
        return "practical_record"
    if "practical test" in name_low or "lab test" in name_low:
        return "practical_test"
    if "practical cie" in name_low or type_low == "practical assessment":
        return "practical_cie"
    if name_low in ("see", "semester end exam", "semester end examination") or type_low == "semester examination":
        return "see"
    return None


def _resolve_course_special_statuses(status_entries: list[tuple[str, str]]) -> tuple[Optional[str], list[str]]:
    """Deterministically resolve course-level special statuses (W, IC, AU, SEE-AB).

    Non-SEE AB (e.g. absent for IA1/IA2/CCA) is converted upstream to 0 marks for that
    assessment component and is never passed here as a course-level AB status.
    """
    if not status_entries:
        return None, []

    distinct_codes = sorted({code for _, code in status_entries})
    admin_codes = sorted({c for c in distinct_codes if c in {"W", "IC", "AU"}})

    if len(admin_codes) >= 2:
        summary = ", ".join(f"{comp}:{code}" for comp, code in status_entries)
        return "IC", [f"Conflicting special statuses ({summary}); marked Incomplete (IC) for review"]

    if len(admin_codes) == 1:
        chosen = admin_codes[0]
        if "AB" in distinct_codes:
            return chosen, [f"Course status {chosen} overrides SEE AB"]
        return chosen, []

    if "AB" in distinct_codes:
        return "AB", []

    return None, []


def get_student_vtu_grade_card(student_id: int, semester_id: Optional[int] = None) -> dict:
    """Build VTU 2022 course grade card and SGPA summary for a student from DB records."""
    student = db.session.get(StudentProfile, student_id)
    if not student:
        return {
            "semesters": [],
            "normal_attendance_threshold": NORMAL_ATTENDANCE_THRESHOLD,
            "condonable_min_attendance": CONDONABLE_MIN_ATTENDANCE,
        }

    marks_rows = (
        StudentMark.query.join(Assessment, StudentMark.assessment_id == Assessment.id)
        .filter(StudentMark.student_id == student_id)
        .order_by(Assessment.id.asc(), StudentMark.id.asc())
        .all()
    )

    subj_map = {}
    comp_map = {}
    special_entries_map = {}
    extra_notes_map = {}
    sem_ids = set()

    for m in marks_rows:
        assess = m.assessment
        if not assess or not assess.subject:
            continue
        subj = assess.subject
        sem_id = assess.semester_id
        if semester_id is not None and sem_id != semester_id:
            continue
        comp = _infer_vtu_component(assess)
        if not comp:
            continue

        key = (sem_id, subj.id)
        subj_map[key] = subj
        sem_ids.add(sem_id)
        comp_map.setdefault(key, {})
        special_entries_map.setdefault(key, [])
        extra_notes_map.setdefault(key, [])

        raw_code = m.status_code.strip().upper() if m.status_code else None
        if raw_code and raw_code in SPECIAL_STATUS_CODES:
            if raw_code == "AB" and comp != "see":
                # Absence in an IA/CCA/practical CIE assessment counts as 0 for that component only
                prev_obt, prev_max = comp_map[key].get(comp, (0.0, 0.0))
                comp_map[key][comp] = (prev_obt + 0.0, prev_max + float(assess.max_marks))
                extra_notes_map[key].append(f"Absent in {assess.name} ({comp}) — counted as 0")
            else:
                special_entries_map[key].append((comp, raw_code))
        else:
            prev_obt, prev_max = comp_map[key].get(comp, (0.0, 0.0))
            comp_map[key][comp] = (prev_obt + float(m.marks_obtained), prev_max + float(assess.max_marks))

    enrollments = (
        StudentEnrollment.query.filter_by(student_id=student_id, status="enrolled")
        .order_by(StudentEnrollment.id.asc())
        .all()
    )
    enrollment_map = {}
    for enr in enrollments:
        if not enr.subject:
            continue
        if semester_id is not None and enr.semester_id != semester_id:
            continue
        key = (enr.semester_id, enr.subject_id)
        enrollment_map[key] = enr
        if key not in subj_map:
            subj_map[key] = enr.subject
            sem_ids.add(enr.semester_id)
            comp_map.setdefault(key, {})
            special_entries_map.setdefault(key, [])
            extra_notes_map.setdefault(key, [])

    semester_cards = []
    for sid in sorted(sem_ids, key=lambda x: ((db.session.get(Semester, x).number if (x is not None and db.session.get(Semester, x)) else 0), x or 0)):
        sem_obj = db.session.get(Semester, sid) if sid is not None else None
        course_rows = []
        for (k_sem, k_subj), subj in sorted(subj_map.items(), key=lambda kv: kv[1].code):
            if k_sem != sid:
                continue
            att_stats = get_student_subject_attendance(student_id, subj.id)
            att_pct = att_stats["percentage"] if att_stats["conducted"] > 0 else None

            enr = enrollment_map.get((k_sem, k_subj))
            condoned = bool(enr.attendance_condoned) if enr else False
            act_done = enr.activity_completed if enr else None

            resolved_status, conflict_notes = _resolve_course_special_statuses(special_entries_map.get((k_sem, k_subj), []))
            grade_info = calculate_subject_grade(
                evaluation_scheme=subj.evaluation_scheme or "regular_theory",
                credits=subj.credits,
                components=comp_map.get((k_sem, k_subj), {}),
                attendance_percentage=att_pct,
                condonation_approved=condoned,
                special_status=resolved_status,
                see_required=bool(subj.see_required),
                activity_completed=act_done,
            )
            combined_reasons = list(dict.fromkeys(grade_info["reasons"] + conflict_notes + extra_notes_map.get((k_sem, k_subj), [])))
            grade_info["reasons"] = combined_reasons

            course_rows.append(
                {
                    "subject_id": subj.id,
                    "subject": subj,
                    "scheme_label": EVALUATION_SCHEMES.get(subj.evaluation_scheme or "regular_theory", subj.evaluation_scheme),
                    "credits": subj.credits,
                    "attendance_pct": att_pct,
                    "attendance_condoned": condoned,
                    **grade_info,
                }
            )

        sgpa_summary = calculate_sgpa(course_rows)
        semester_cards.append(
            {
                "semester": sem_obj,
                "courses": course_rows,
                "sgpa_summary": sgpa_summary,
            }
        )

    return {
        "semesters": semester_cards,
        "normal_attendance_threshold": NORMAL_ATTENDANCE_THRESHOLD,
        "condonable_min_attendance": CONDONABLE_MIN_ATTENDANCE,
    }
