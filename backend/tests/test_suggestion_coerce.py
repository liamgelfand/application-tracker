from app.models import ApplicationStatus
from app.services.suggestion_service import _coerce_status, build_suggestion_from_analysis


def test_coerce_status_accepts_list():
    assert _coerce_status(["interview"]) == ApplicationStatus.interview
    assert _coerce_status([]) is None
    assert _coerce_status(5) is None


def test_build_suggestion_tolerates_list_fields():
    s = build_suggestion_from_analysis(
        {"is_job_related": True, "kind": "status_change", "suggested_status": ["interview"],
         "company": ["Cigna"], "title": ["SWE"], "summary": "x"},
        sender="a@b.com", subject="Re: discussion", snippet="hello",
    )
    assert s is not None
