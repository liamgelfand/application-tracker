import { describe, expect, it } from "vitest";
import { makeOffer } from "../test/fixtures";
import {
  DEFAULT_WEIGHTS,
  daysUntil,
  deadlineLabel,
  parseWeights,
  scoreOffers,
  urgentOffers,
} from "./offers";

const offer = makeOffer;
const today = new Date(2026, 11, 10);

describe("scoreOffers", () => {
  it("scores the best offer 100 when it wins on every weighted axis", () => {
    const a = offer(1, {
      first_year_total: 200000,
      base_salary: 150000,
      pto_days: 30,
      work_mode: "remote",
    });
    const b = offer(2, {
      first_year_total: 100000,
      base_salary: 75000,
      pto_days: 15,
      work_mode: "onsite",
    });
    const scores = scoreOffers([a, b], DEFAULT_WEIGHTS);
    expect(scores.get(1)).toBe(100);
    expect(scores.get(2)).toBe(Math.round(((5 * 0.5 + 2 * 0.5 + 1 * 0.5) / 9) * 100));
  });

  it("follows the weights", () => {
    const rich = offer(1, { first_year_total: 200000, work_mode: "onsite" });
    const remote = offer(2, { first_year_total: 100000, work_mode: "remote" });
    const money = scoreOffers([rich, remote], { total: 10, base: 0, pto: 0, flexibility: 0 });
    expect(money.get(1)).toBe(100);
    const flex = scoreOffers([rich, remote], { total: 0, base: 0, pto: 0, flexibility: 10 });
    expect(flex.get(2)).toBe(100);
    expect(flex.get(1)).toBe(0);
  });

  it("gives zero when every weight is zero", () => {
    const zero = { total: 0, base: 0, pto: 0, flexibility: 0 };
    expect(scoreOffers([offer(1)], zero).get(1)).toBe(0);
  });
});

describe("parseWeights", () => {
  it("falls back to defaults and clamps", () => {
    expect(parseWeights(null)).toEqual(DEFAULT_WEIGHTS);
    expect(parseWeights("not json")).toEqual(DEFAULT_WEIGHTS);
    expect(parseWeights('{"total": 99, "pto": -3, "base": "x"}')).toEqual({
      ...DEFAULT_WEIGHTS,
      total: 10,
      pto: 0,
    });
  });
});

describe("deadlines", () => {
  it("counts whole days", () => {
    expect(daysUntil("2026-12-10", today)).toBe(0);
    expect(daysUntil("2026-12-13", today)).toBe(3);
    expect(daysUntil("2026-12-08", today)).toBe(-2);
    expect(deadlineLabel("2026-12-11", today)).toBe("due tomorrow");
    expect(deadlineLabel("2026-12-08", today)).toBe("passed 2 days ago");
  });

  it("flags only open offers with a near or past deadline, soonest first", () => {
    const list = [
      offer(1, { deadline: "2026-12-12" }),
      offer(2, { deadline: "2026-12-09" }),
      offer(3, { deadline: "2026-12-30" }),
      offer(4, { deadline: "2026-12-11", status: "declined" }),
      offer(5),
    ];
    expect(urgentOffers(list, 7, today).map((o) => o.id)).toEqual([2, 1]);
  });
});
