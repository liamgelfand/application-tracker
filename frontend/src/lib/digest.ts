import type { Digest } from "../api/types";

export const DIGEST_NOTIFIED_KEY = "digestNotifiedAt";
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

/** One line for the weekly desktop notification. */
export function digestSummary(d: Digest): string {
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const parts = [plural(d.new_applications, "new application")];
  const progress =
    d.online_assessments + d.phone_screens + d.interviews + d.offers;
  if (progress > 0) parts.push(`${progress} moved forward`);
  if (d.offers > 0) parts.push(plural(d.offers, "offer"));
  if (d.follow_ups_due > 0) parts.push(`${d.follow_ups_due} to follow up`);
  if (d.pending_review > 0) parts.push(`${d.pending_review} to review`);
  return `This week: ${parts.join(", ")}.`;
}

/**
 * Whether the weekly digest notification is due. The first check only starts
 * the clock, so a fresh install isn't greeted with a notification.
 */
export function shouldNotifyDigest(lastIso: string | null, now: number): boolean {
  if (!lastIso) return false;
  const last = Date.parse(lastIso);
  if (Number.isNaN(last)) return false;
  return now - last >= WEEK_MS;
}
