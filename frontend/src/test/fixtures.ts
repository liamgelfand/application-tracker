import type { Digest } from "../api/types";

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
