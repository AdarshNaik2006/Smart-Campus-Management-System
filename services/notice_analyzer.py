"""AI-Powered Smart Notice Analyzer (Local NLP / Rule-Based Extraction).

Extracts structured metadata from plain text, PDF, or DOCX notices without
requiring any paid external AI APIs. Never fabricates departments or deadlines
when absent, reports transparent confidence indicators, and requires explicit
Admin review and approval before distribution.
"""

import json
import os
import re
from datetime import date, datetime
from typing import Optional

from dateutil import parser as date_parser
from docx import Document as DocxDocument
from pypdf import PdfReader

from database.models import Department, Section, Semester, StudentProfile, User


ROMAN_TO_INT = {
    "i": 1,
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
    "vi": 6,
    "vii": 7,
    "viii": 8,
}

CATEGORY_KEYWORDS = {
    "Placement": ["placement", "internship", "recruit", "campus drive", "interview", "resume", "aptitude", "company", "tpo"],
    "Examination": ["exam", "examination", "timetable", "hall ticket", "revaluation", "internal assessment", "ia-", "viva", "practical exam", "result"],
    "Academic": ["assignment", "project", "syllabus", "lab", "submission", "attendance", "class", "lecture", "seminar", "workshop", "course"],
    "Event": ["hackathon", "fest", "cultural", "sports", "symposium", "celebration", "annual day", "competition", "club"],
    "Administrative": ["fee", "scholarship", "hostel", "transport", "bus", "library", "id card", "document", "verification", "office", "holiday"],
}

HIGH_PRIORITY_TERMS = [
    "urgent", "immediate", "immediately", "mandatory", "compulsory", "must",
    "last date", "final date", "deadline", "strictly", "important", "attention",
    "before", "no extension", "hall ticket", "exam", "placement",
]

MEDIUM_PRIORITY_TERMS = [
    "reminder", "schedule", "register", "submit", "apply", "requested", "kindly",
    "workshop", "seminar", "update",
]

ACTION_VERBS = [
    "register", "submit", "apply", "attend", "pay", "collect", "verify",
    "report", "complete", "fill", "upload", "enroll", "enrol", "participate",
    "contact", "bring", "download",
]

MONTH_NAMES = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)


def extract_text_from_file(file_path: str) -> str:
    """Extract plain text from .txt, .pdf, or .docx notice documents."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".txt":
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    if ext == ".pdf":
        try:
            reader = PdfReader(file_path)
            pages = [page.extract_text() or "" for page in reader.pages]
            return "\n".join(pages).strip()
        except Exception as exc:
            raise ValueError(f"Could not extract text from PDF document: {exc}") from exc
    if ext == ".docx":
        try:
            doc = DocxDocument(file_path)
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        parts.append(row_text)
            return "\n".join(parts).strip()
        except Exception as exc:
            raise ValueError(f"Could not extract text from DOCX document: {exc}") from exc
    raise ValueError(f"Unsupported document format: {ext}")


AMBIGUOUS_SHORT_CODES = {"it", "me", "ce", "ee", "ec", "cs", "is", "in", "at", "or", "to", "be", "as"}


def _detect_department(text: str, departments: list[Department]) -> tuple[Optional[Department], str]:
    """Match against configured DB departments without hardcoding college-specific names."""
    lowered = text.lower()
    for dept in departments:
        code = dept.code.strip()
        code_low = code.lower()
        if len(code) <= 2 or code_low in AMBIGUOUS_SHORT_CODES:
            # Match short or stopword-like codes (e.g., ME, IT, CE) case-sensitively
            if re.search(rf"\b{re.escape(code)}\b", text):
                return dept, f"Matched department code '{dept.code}'"
        else:
            if re.search(rf"\b{re.escape(code_low)}\b", lowered):
                return dept, f"Matched department code '{dept.code}'"
        if dept.name.lower() in lowered:
            return dept, f"Matched department name '{dept.name}'"
    if re.search(r"\ball\s+(departments|branches|students)\b", lowered):
        return None, "Explicitly addressed to all departments"
    return None, "No specific department mentioned"


def _detect_semester(text: str) -> tuple[Optional[int], str]:
    lowered = text.lower()
    # e.g. "5th semester", "5th sem", "semester 5", "sem 5", "5 semester"
    patterns = [
        r"\b([1-8])(?:st|nd|rd|th)?\s*(?:semester|sem)\b",
        r"\b(?:semester|sem)\s*[-:]?\s*([1-8])\b",
    ]
    for pat in patterns:
        m = re.search(pat, lowered)
        if m:
            sem_num = int(m.group(1))
            return sem_num, f"Matched semester {sem_num}"

    # Roman numerals e.g. "V semester", "sem IV"
    roman_pat_1 = r"\b(viii|vii|vi|iv|v|iii|ii|i)\s*(?:semester|sem)\b"
    roman_pat_2 = r"\b(?:semester|sem)\s*[-:]?\s*(viii|vii|vi|iv|v|iii|ii|i)\b"
    for pat in (roman_pat_1, roman_pat_2):
        m = re.search(pat, lowered)
        if m:
            sem_num = ROMAN_TO_INT[m.group(1)]
            return sem_num, f"Matched Roman numeral semester {sem_num}"

    return None, "No specific semester mentioned"


def _detect_section(text: str, sections: list[Section]) -> tuple[Optional[Section], str]:
    lowered = text.lower()
    for sec in sections:
        sec_low = sec.name.lower()
        patterns = [
            rf"\b(?:section|sec)\s*[-:]?\s*{re.escape(sec_low)}\b",
            rf"\b{re.escape(sec_low)}\s+section\b",
            rf"-\s*{re.escape(sec_low)}\b",
        ]
        for pat in patterns:
            if re.search(pat, lowered):
                return sec, f"Matched section '{sec.name}'"
    return None, "No specific section mentioned"


def _detect_category(text: str) -> tuple[str, str]:
    lowered = text.lower()
    scores = {}
    for cat, words in CATEGORY_KEYWORDS.items():
        scores[cat] = sum(1 for w in words if w in lowered)
    best_cat = max(scores, key=scores.get)
    if scores[best_cat] > 0:
        return best_cat, f"Category '{best_cat}' inferred from {scores[best_cat]} keyword match(es)"
    return "General", "No specialized category keywords found; defaulted to General"


def _extract_dates_and_deadline(text: str) -> tuple[list[str], Optional[str], Optional[date], str]:
    """Extract mentioned dates and identify deadline if contextually indicated."""
    date_patterns = [
        rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTH_NAMES})(?:\s*,?\s*\d{{4}})?\b",
        rf"\b(?:{MONTH_NAMES})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s*,?\s*\d{{4}})?\b",
        r"\b\d{4}-\d{2}-\d{2}\b",
        r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
    ]
    found_matches = []
    for pat in date_patterns:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            raw = m.group(0).strip()
            if raw not in [x[0] for x in found_matches]:
                found_matches.append((raw, m.start(), m.end()))

    found_matches.sort(key=lambda x: x[1])
    extracted_dates = [m[0] for m in found_matches]

    if not found_matches:
        return [], None, None, "No dates or deadlines detected in text"

    deadline_raw = None
    deadline_parsed: Optional[date] = None
    deadline_cues = ("before", "by", "on or before", "last date", "deadline", "due", "until", "till", "latest by")

    for raw, start, _ in found_matches:
        context_before = text[max(0, start - 35):start].lower()
        if any(cue in context_before for cue in deadline_cues):
            deadline_raw = raw
            break

    if not deadline_raw and len(found_matches) == 1:
        # Single date mentioned alongside action terms is often the key deadline/event date
        if any(term in text.lower() for term in ("last", "due", "submit", "register", "apply", "before")):
            deadline_raw = found_matches[0][0]

    if deadline_raw:
        try:
            cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", deadline_raw, flags=re.IGNORECASE)
            default_dt = datetime(date.today().year, date.today().month, date.today().day)
            parsed = date_parser.parse(cleaned, dayfirst=True, default=default_dt)
            deadline_parsed = parsed.date()
        except Exception:
            deadline_parsed = None

    note = f"Extracted {len(extracted_dates)} date(s)"
    if deadline_raw:
        note += f"; identified '{deadline_raw}' as deadline"
    return extracted_dates, deadline_raw, deadline_parsed, note


def _detect_priority(text: str, has_deadline: bool) -> tuple[str, str]:
    lowered = text.lower()
    high_hits = sum(1 for t in HIGH_PRIORITY_TERMS if t in lowered)
    med_hits = sum(1 for t in MEDIUM_PRIORITY_TERMS if t in lowered)

    if high_hits >= 1 or (has_deadline and any(w in lowered for w in ("must", "mandatory", "before", "last date", "deadline", "register"))):
        return "High Priority", f"High priority due to urgency/mandatory cues ({high_hits} term(s)) or explicit deadline"
    if med_hits >= 1 or has_deadline:
        return "Medium Priority", "Medium priority due to action/schedule cues"
    return "General", "No urgency indicators detected; assigned General priority"


def _extract_action_required(text: str) -> Optional[str]:
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    action_sentences = []
    for sent in sentences:
        low = sent.lower()
        if any(re.search(rf"\b{verb}\b", low) for verb in ACTION_VERBS):
            cleaned = sent.strip().rstrip(".")
            # Try to extract the verb phrase from "must <action>" or "<verb> ..."
            m = re.search(
                rf"\b(?:must|should|need to|are required to|requested to|advised to)?\s*((?:{'|'.join(ACTION_VERBS)})\b[^.;]*)",
                sent,
                flags=re.IGNORECASE,
            )
            if m:
                phrase = m.group(1).strip()
                # Trim trailing deadline clause if desired or keep clear concise phrase
                phrase = re.sub(r"\s+(?:on or before|before|by|until|till)\s+.*$", "", phrase, flags=re.IGNORECASE).strip()
                if phrase:
                    action_sentences.append(phrase[0].upper() + phrase[1:])
            else:
                action_sentences.append(cleaned)
    if action_sentences:
        return "; ".join(dict.fromkeys(action_sentences))[:300]
    return None


def analyze_notice_text(title: str, content: str, document_text: str = "") -> dict:
    """Analyze notice content and return structured recommendations with confidence indicators."""
    combined = "\n".join(part for part in [title.strip(), content.strip(), document_text.strip()] if part).strip()

    departments = Department.query.filter_by(is_active=True).order_by(Department.code).all()
    sections = Section.query.filter_by(is_active=True).order_by(Section.name).all()
    semesters = {s.number: s for s in Semester.query.all()}

    dept, dept_note = _detect_department(combined, departments)
    sem_num, sem_note = _detect_semester(combined)
    sec, sec_note = _detect_section(combined, sections)
    category, cat_note = _detect_category(combined)
    dates_list, deadline_raw, deadline_date, date_note = _extract_dates_and_deadline(combined)
    priority, prio_note = _detect_priority(combined, has_deadline=bool(deadline_raw))
    action_required = _extract_action_required(combined)

    # Target audience human summary
    audience_parts = []
    if sem_num:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(sem_num, "th")
        audience_parts.append(f"{sem_num}{suffix} semester")
    if dept:
        audience_parts.append(dept.code)
    if sec:
        audience_parts.append(f"Section {sec.name}")

    if audience_parts:
        target_summary = " ".join(audience_parts) + " students"
    else:
        target_summary = "All campus users (no specific department/semester restriction detected)"

    # Transparent confidence calculation
    signals = 0
    if dept:
        signals += 1
    if sem_num:
        signals += 1
    if deadline_raw or dates_list:
        signals += 1
    if action_required:
        signals += 1
    if category != "General":
        signals += 1

    confidence = round(min(0.95, 0.35 + signals * 0.12), 2)
    notes = [dept_note, sem_note, sec_note, cat_note, date_note, prio_note]

    semester_obj = semesters.get(sem_num) if sem_num else None

    # Recommended student recipients based on detected targeting
    recipient_query = StudentProfile.query.join(User, StudentProfile.user_id == User.id).filter(User.is_active.is_(True))
    if dept:
        recipient_query = recipient_query.filter(StudentProfile.department_id == dept.id)
    if semester_obj:
        recipient_query = recipient_query.filter(StudentProfile.semester_id == semester_obj.id)
    if sec:
        recipient_query = recipient_query.filter(StudentProfile.section_id == sec.id)

    matched_students = recipient_query.all()
    if dept or semester_obj or sec:
        recommended_user_ids = [s.user_id for s in matched_students]
    else:
        recommended_user_ids = [u.id for u in User.query.filter_by(is_active=True).all()]

    return {
        "extracted_text": combined,
        "department_id": dept.id if dept else None,
        "detected_department": dept.code if dept else None,
        "semester_id": semester_obj.id if semester_obj else None,
        "detected_semester": sem_num,
        "section_id": sec.id if sec else None,
        "detected_section": sec.name if sec else None,
        "detected_category": category,
        "detected_priority": priority,
        "detected_dates": dates_list,
        "detected_dates_json": json.dumps(dates_list),
        "detected_deadline": deadline_raw,
        "deadline_date": deadline_date,
        "detected_action": action_required,
        "target_audience_summary": target_summary,
        "target_all": not (dept or semester_obj or sec),
        "confidence_score": confidence,
        "confidence_notes": " | ".join(notes),
        "recommended_recipient_count": len(recommended_user_ids),
        "recommended_user_ids": recommended_user_ids,
    }
