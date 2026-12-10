import { describe, expect, it } from "vitest";
import { makeDigest } from "../test/fixtures";
import { digestSummary, shouldNotifyDigest } from "./digest";

const DAY = 24 * 60 * 60 * 1000;

describe("shouldNotifyDigest", () => {
  const now = Date.parse("2026-06-08T12:00:00Z");

  it("only starts the clock on first run", () => {
    expect(shouldNotifyDigest(null, now)).toBe(false);
  });

  it("waits a full week between notifications", () => {
    expect(shouldNotifyDigest(new Date(now - 6 * DAY).toISOString(), now)).toBe(false);
    expect(shouldNotifyDigest(new Date(now - 7 * DAY).toISOString(), now)).toBe(true);
  });

  it("ignores a garbled timestamp", () => {
    expect(shouldNotifyDigest("not a date", now)).toBe(false);
  });
});

describe("digestSummary", () => {
  it("summarises a quiet week", () => {
    expect(digestSummary(makeDigest())).toBe("This week: 0 new applications.");
  });

  it("mentions progress and what needs attention", () => {
    const text = digestSummary(
      makeDigest({
        new_applications: 1,
        interviews: 2,
        offers: 1,
        follow_ups_due: 3,
        pending_review: 4,
      })
    );
    expect(text).toBe(
      "This week: 1 new application, 3 moved forward, 1 offer, 3 to follow up, 4 to review."
    );
  });
});
