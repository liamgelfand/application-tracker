"""Tailoring suggestions for one application, based on the user's base resume.

Output is for copy-and-paste only; nothing is written back. The keyword-gap
analysis is always deterministic. The active LLM, when there is one, adds
rewritten bullets and a cover-letter draft; without it (or if it fails) the
report is the keyword gap alone.

The model is told never to invent experience, and every rewritten bullet must
quote a line that really is in the resume, so a rewrite can't be attached to
something the user never wrote.
"""

from __future__ import annotations

import logging
import re
from collections import Counter

from sqlalchemy.orm import Session

from ..models import Application
from ..schemas import BulletSuggestionOut, ResumeTailoringOut
from .llm.service import LLMError, LLMNotConfigured, complete_json

logger = logging.getLogger("tracker.resume_tailor")

MAX_KEYWORDS = 20
MAX_BULLETS = 8
MAX_BULLET_LEN = 500
MAX_COVER_LETTER_LEN = 3000
# Prompt budget: enough for a long posting and resume without a huge request.
MAX_PROMPT_DESCRIPTION = 6000
MAX_PROMPT_RESUME = 12000

_SYSTEM_PROMPT = (
    "You help a job seeker tailor their application to one job posting. "
    "STRICT RULES: use ONLY facts that appear in the candidate's resume. Never "
    "invent or imply experience, employers, titles, dates, metrics, skills, "
    "tools or credentials that are not in the resume. If the posting wants "
    "something the resume does not show, do not claim it; leave it out. "
    "Rewrite at most 6 existing resume bullets so they better reflect the "
    "posting's wording while keeping every fact the same. For each, copy the "
    "original bullet exactly as it appears in the resume. Also write a cover "
    "letter draft under 250 words in the first person, ending with the "
    "signature line '[Your name]', again using only facts from the resume. "
    'Respond with JSON only: {"bullets": [{"original": "...", "suggested": '
    '"..."}], "cover_letter": "..."}'
)

_STOPWORDS = frozenset(
    """
    a about above across after all also an and any are as at be been being but by can
    could do does each etc for from has have having how if in including into is it its
    may more most must new no not of on one or other our out over per such than that the
    their them then there these they this to up us use using was we well what when where
    which while who will with within without work working would you your able ability
    apply applicants application candidate candidates company employees employer
    environment equal experience including job join looking opportunity people position
    preferred required requirements responsibilities role skills strong team teams time
    understanding years year plus based build building day knowledge may need needs
    help make part related responsible role salary benefits location full part
    """.split()
)

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#./-]*[A-Za-z0-9+#]|[A-Za-z]")


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def _contains_term(haystack: str, term: str) -> bool:
    """Whole-word match, so "java" doesn't match inside "javascript"."""
    pattern = r"(?<![A-Za-z0-9+#])" + re.escape(term.lower()) + r"(?![A-Za-z0-9+#])"
    return re.search(pattern, haystack.lower()) is not None


def extract_keywords(app: Application) -> list[str]:
    """Skills listed on the application first, then frequent posting terms."""
    seen: dict[str, str] = {}

    def add(term: str) -> None:
        term = term.strip().strip(".,;:()")
        if term and term.lower() not in seen:
            seen[term.lower()] = term

    for skill in (app.skills or "").split(","):
        if 1 < len(skill.strip()) <= 60:
            add(skill)

    counts: Counter[str] = Counter()
    first_seen: dict[str, str] = {}
    for token in _TOKEN_RE.findall(app.description or ""):
        key = token.lower().strip(".-/")
        if len(key) < 3 or key in _STOPWORDS or key.isdigit():
            continue
        counts[key] += 1
        first_seen.setdefault(key, token.strip(".-/"))
    # Words that occur once are mostly prose; repeated ones, or ones written
    # like a technology name (C++, Node.js, CamelCase), are the signal.
    for key, n in counts.most_common():
        token = first_seen[key]
        techy = bool(re.search(r"[A-Z].*[A-Z]|[+#.]|\d", token)) or token.isupper()
        if n >= 2 or techy:
            add(token)
    return list(seen.values())[:MAX_KEYWORDS]


def keyword_gap(app: Application, resume: str) -> tuple[list[str], list[str]]:
    """(matched, missing) keywords from the posting, judged against the resume."""
    matched: list[str] = []
    missing: list[str] = []
    for kw in extract_keywords(app):
        (matched if _contains_term(resume, kw) else missing).append(kw)
    return matched, missing


def _clean(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:limit] if value else None


def _grounded_bullets(data: dict, resume: str) -> list[BulletSuggestionOut]:
    """Keep only rewrites whose original line really is in the resume."""
    resume_norm = _normalize(resume)
    out: list[BulletSuggestionOut] = []
    raw = data.get("bullets")
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        original = _clean(item.get("original"), MAX_BULLET_LEN)
        suggested = _clean(item.get("suggested"), MAX_BULLET_LEN)
        if not original or not suggested:
            continue
        if _normalize(original).lstrip("-•*· ") not in resume_norm:
            continue
        out.append(BulletSuggestionOut(original=original, suggested=suggested))
        if len(out) >= MAX_BULLETS:
            break
    return out


def build_tailoring(db: Session, app: Application, resume: str) -> ResumeTailoringOut:
    matched, missing = keyword_gap(app, resume)
    # Read before the LLM call releases the session.
    facts = (
        f"Company: {app.company}\nRole: {app.title}\n\n"
        f"JOB POSTING:\n{(app.description or '')[:MAX_PROMPT_DESCRIPTION]}\n\n"
        f"Skills listed: {app.skills or 'n/a'}\n\n"
        f"CANDIDATE RESUME:\n{resume[:MAX_PROMPT_RESUME]}"
    )
    base = {"matched_keywords": matched, "missing_keywords": missing}

    try:
        data = complete_json(
            db,
            [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": facts},
            ],
            temperature=0.3,
        )
    except LLMNotConfigured:
        note = "No AI provider is configured, so this is a keyword-gap report only."
    except LLMError as exc:
        logger.warning("Resume tailoring fell back to keyword gaps: %s", exc)
        note = "The AI provider failed, so this is a keyword-gap report only."
    else:
        if isinstance(data, dict):
            bullets = _grounded_bullets(data, resume)
            letter = _clean(data.get("cover_letter"), MAX_COVER_LETTER_LEN)
            if bullets or letter:
                return ResumeTailoringOut(
                    source="llm",
                    bullet_suggestions=bullets,
                    cover_letter=letter,
                    **base,
                )
        note = "The AI reply was unusable, so this is a keyword-gap report only."

    return ResumeTailoringOut(source="keywords", note=note, **base)
