import { describe, expect, it } from "vitest";
import {
  asKind,
  formatInterviewTime,
  isValidTimeZone,
  utcToZonedLocal,
  zonedToUtc,
} from "./interviews";

describe("zonedToUtc", () => {
  it("applies the DST rules of the date, either side of spring forward", () => {
    // New York changed on 2026-03-08: UTC-5 before, UTC-4 after.
    expect(zonedToUtc("2026-03-07T14:00", "America/New_York")).toBe("2026-03-07T19:00:00.000Z");
    expect(zonedToUtc("2026-03-09T14:00", "America/New_York")).toBe("2026-03-09T18:00:00.000Z");
  });

  it("matches the backend for skipped and repeated hours", () => {
    expect(zonedToUtc("2026-03-08T02:30", "America/New_York")).toBe("2026-03-08T07:30:00.000Z");
    expect(zonedToUtc("2026-11-01T01:30", "America/New_York")).toBe("2026-11-01T05:30:00.000Z");
  });

  it("handles southern-hemisphere and half-hour zones", () => {
    expect(zonedToUtc("2026-01-15T09:00", "Australia/Sydney")).toBe("2026-01-14T22:00:00.000Z");
    expect(zonedToUtc("2026-07-15T09:00", "Australia/Sydney")).toBe("2026-07-14T23:00:00.000Z");
    expect(zonedToUtc("2026-03-04T14:00", "Asia/Kolkata")).toBe("2026-03-04T08:30:00.000Z");
    expect(zonedToUtc("2026-03-04T14:00", "UTC")).toBe("2026-03-04T14:00:00.000Z");
  });

  it("rejects bad input", () => {
    expect(zonedToUtc("", "UTC")).toBeNull();
    expect(zonedToUtc("2026-03-04T14:00", "Mars/Olympus")).toBeNull();
  });
});

describe("utcToZonedLocal", () => {
  it("round-trips with zonedToUtc", () => {
    const iso = zonedToUtc("2026-03-09T14:00", "America/New_York")!;
    expect(utcToZonedLocal(iso, "America/New_York")).toBe("2026-03-09T14:00");
    expect(utcToZonedLocal(iso, "Asia/Kolkata")).toBe("2026-03-09T23:30");
    expect(utcToZonedLocal("nope", "UTC")).toBe("");
  });
});

describe("misc", () => {
  it("formats in the interview's zone", () => {
    expect(formatInterviewTime("2026-03-09T18:00:00Z", "America/New_York")).toMatch(
      /Mon, Mar 9, 2:00 PM EDT/
    );
    expect(formatInterviewTime("2026-03-07T19:00:00Z", "America/New_York")).toMatch(/2:00 PM EST/);
  });

  it("validates zones and kinds", () => {
    expect(isValidTimeZone("America/New_York")).toBe(true);
    expect(isValidTimeZone("nope")).toBe(false);
    expect(isValidTimeZone("")).toBe(false);
    expect(asKind("phone")).toBe("phone");
    expect(asKind("party")).toBe("video");
    expect(asKind(null)).toBe("video");
  });
});
