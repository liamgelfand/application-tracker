import { describe, expect, it } from "vitest";
import type { Application } from "../api/types";
import { DEFAULT_VIEW_CONFIG, sameConfig, sortApplications } from "./views";

const app = (id: number, over: Partial<Application> = {}): Application => ({
  id,
  company: `Co${id}`,
  title: "SWE",
  location: null,
  url: null,
  source: null,
  salary: null,
  status: "applied",
  description: null,
  skills: null,
  notes: null,
  contact_email: null,
  job_id: null,
  date_applied: null,
  tags: [],
  created_at: "2025-01-01T00:00:00",
  updated_at: "2025-01-01T00:00:00",
  ...over,
});

describe("sortApplications", () => {
  it("sorts by company case-insensitively in both directions", () => {
    const apps = [app(1, { company: "beta" }), app(2, { company: "Alpha" })];
    expect(sortApplications(apps, "company", "asc").map((a) => a.id)).toEqual([2, 1]);
    expect(sortApplications(apps, "company", "desc").map((a) => a.id)).toEqual([1, 2]);
  });

  it("puts undated applications last for date_applied either way", () => {
    const apps = [
      app(1),
      app(2, { date_applied: "2025-02-01T00:00:00" }),
      app(3, { date_applied: "2025-03-01T00:00:00" }),
    ];
    expect(sortApplications(apps, "date_applied", "asc").map((a) => a.id)).toEqual([2, 3, 1]);
    expect(sortApplications(apps, "date_applied", "desc").map((a) => a.id)).toEqual([3, 2, 1]);
  });

  it("sorts by pipeline stage and is stable on ties", () => {
    const apps = [
      app(1, { status: "offer" }),
      app(2, { status: "saved" }),
      app(3, { status: "saved" }),
    ];
    expect(sortApplications(apps, "status", "asc").map((a) => a.id)).toEqual([2, 3, 1]);
  });

  it("does not mutate its input", () => {
    const apps = [app(1, { company: "b" }), app(2, { company: "a" })];
    sortApplications(apps, "company", "asc");
    expect(apps[0].id).toBe(1);
  });
});

describe("sameConfig", () => {
  it("ignores tag order but not other fields", () => {
    const a = { ...DEFAULT_VIEW_CONFIG, tag_ids: [1, 2] };
    expect(sameConfig(a, { ...a, tag_ids: [2, 1] })).toBe(true);
    expect(sameConfig(a, { ...a, search: "x" })).toBe(false);
    expect(sameConfig(a, { ...a, direction: "asc" })).toBe(false);
  });
});
