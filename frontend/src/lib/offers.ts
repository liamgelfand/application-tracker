import type { OfferStatus, OfferWithApplication, WorkMode } from "../api/types";

export const OFFER_STATUSES: { value: OfferStatus; label: string }[] = [
  { value: "pending", label: "Pending" },
  { value: "negotiating", label: "Negotiating" },
  { value: "accepted", label: "Accepted" },
  { value: "declined", label: "Declined" },
  { value: "expired", label: "Expired" },
];

export const WORK_MODES: { value: WorkMode; label: string }[] = [
  { value: "onsite", label: "Onsite" },
  { value: "hybrid", label: "Hybrid" },
  { value: "remote", label: "Remote" },
];

export function statusLabel(status: OfferStatus): string {
  return OFFER_STATUSES.find((s) => s.value === status)?.label ?? status;
}

export function workModeLabel(mode: WorkMode | null): string {
  return WORK_MODES.find((m) => m.value === mode)?.label ?? "—";
}

export function formatMoney(value: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

/** Offers that can still be acted on. */
export function isOpen(status: OfferStatus): boolean {
  return status === "pending" || status === "negotiating";
}

// ---- Weighted comparison ----
export interface Weights {
  total: number;
  base: number;
  pto: number;
  flexibility: number;
}

export const DEFAULT_WEIGHTS: Weights = { total: 5, base: 2, pto: 1, flexibility: 1 };
export const WEIGHTS_KEY = "offerWeights";
export const MAX_WEIGHT = 10;

const FLEX: Record<WorkMode, number> = { onsite: 0, hybrid: 0.5, remote: 1 };

/** Stored weights, falling back to the defaults for anything missing or invalid. */
export function parseWeights(raw: string | null): Weights {
  if (!raw) return { ...DEFAULT_WEIGHTS };
  try {
    const data = JSON.parse(raw) as Partial<Record<keyof Weights, unknown>>;
    const out = { ...DEFAULT_WEIGHTS };
    for (const key of Object.keys(out) as (keyof Weights)[]) {
      const v = data[key];
      if (typeof v === "number" && Number.isFinite(v)) {
        out[key] = Math.max(0, Math.min(MAX_WEIGHT, v));
      }
    }
    return out;
  } catch {
    return { ...DEFAULT_WEIGHTS };
  }
}

function relative(value: number, max: number): number {
  return max > 0 ? value / max : 0;
}

/**
 * 0-100 score per offer id. Money and PTO are scaled against the best offer in
 * the set; flexibility is onsite 0, hybrid 0.5, remote 1. All-zero weights give
 * every offer 0.
 */
export function scoreOffers(
  offers: OfferWithApplication[],
  weights: Weights
): Map<number, number> {
  const maxTotal = Math.max(0, ...offers.map((o) => o.first_year_total));
  const maxBase = Math.max(0, ...offers.map((o) => o.base_salary));
  const maxPto = Math.max(0, ...offers.map((o) => o.pto_days ?? 0));
  const weightSum = weights.total + weights.base + weights.pto + weights.flexibility;
  const scores = new Map<number, number>();
  for (const o of offers) {
    const raw =
      weights.total * relative(o.first_year_total, maxTotal) +
      weights.base * relative(o.base_salary, maxBase) +
      weights.pto * relative(o.pto_days ?? 0, maxPto) +
      weights.flexibility * (o.work_mode ? FLEX[o.work_mode] : 0);
    scores.set(o.id, weightSum > 0 ? Math.round((raw / weightSum) * 100) : 0);
  }
  return scores;
}

/** Whole days from `today` to a "YYYY-MM-DD" deadline (negative once passed). */
export function daysUntil(deadline: string, today: Date = new Date()): number {
  const [y, m, d] = deadline.split("-").map(Number);
  const start = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((Date.UTC(y, m - 1, d) - start) / 86_400_000);
}

/** Open offers whose deadline is within `withinDays` (or already passed), soonest first. */
export function urgentOffers(
  offers: OfferWithApplication[],
  withinDays = 7,
  today: Date = new Date()
): OfferWithApplication[] {
  return offers
    .filter((o) => o.deadline && isOpen(o.status) && daysUntil(o.deadline, today) <= withinDays)
    .sort((a, b) => (a.deadline ?? "").localeCompare(b.deadline ?? ""));
}

export function deadlineLabel(deadline: string, today: Date = new Date()): string {
  const days = daysUntil(deadline, today);
  if (days < 0) return `passed ${-days} day${days === -1 ? "" : "s"} ago`;
  if (days === 0) return "due today";
  if (days === 1) return "due tomorrow";
  return `due in ${days} days`;
}
