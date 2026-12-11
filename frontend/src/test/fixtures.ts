import type { Digest, OfferWithApplication } from "../api/types";

export function makeDigest(overrides: Partial<Digest> = {}): Digest {
  return {
    period_start: "2026-06-01T00:00:00Z",
    period_end: "2026-06-08T00:00:00Z",
    new_applications: 0,
    status_changes: 0,
    online_assessments: 0,
    phone_screens: 0,
    interviews: 0,
    offers: 0,
    newly_ghosted: 0,
    pending_review: 0,
    follow_ups_due: 0,
    recent_changes: [],
    ...overrides,
  };
}

export function makeOffer(
  id: number,
  extra: Partial<OfferWithApplication> = {}
): OfferWithApplication {
  return {
    id,
    application_id: id,
    company: `Co${id}`,
    title: "SWE",
    base_salary: 100000,
    bonus: 0,
    equity: 0,
    equity_vest_years: 4,
    sign_on: 0,
    pto_days: null,
    benefits_notes: null,
    location: null,
    work_mode: null,
    start_date: null,
    deadline: null,
    status: "pending",
    first_year_total: 100000,
    created_at: "2026-01-01T00:00:00",
    updated_at: "2026-01-01T00:00:00",
    ...extra,
  };
}
