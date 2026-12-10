import type { InterviewKind } from "../api/types";

export const INTERVIEW_KINDS: { value: InterviewKind; label: string }[] = [
  { value: "phone", label: "Phone" },
  { value: "video", label: "Video" },
  { value: "onsite", label: "Onsite" },
  { value: "technical", label: "Technical" },
  { value: "behavioral", label: "Behavioral" },
  { value: "final", label: "Final round" },
  { value: "other", label: "Other" },
];

const KIND_VALUES = new Set<string>(INTERVIEW_KINDS.map((k) => k.value));

export function kindLabel(kind: string): string {
  return INTERVIEW_KINDS.find((k) => k.value === kind)?.label ?? "Interview";
}

/** A kind guessed by the backend, or the default when it guessed nothing valid. */
export function asKind(kind: string | null | undefined): InterviewKind {
  return kind && KIND_VALUES.has(kind) ? (kind as InterviewKind) : "video";
}

export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** IANA names for a datalist; empty where the runtime cannot list them. */
export function timeZoneOptions(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  try {
    return intl.supportedValuesOf?.("timeZone") ?? [];
  } catch {
    return [];
  }
}

export function isValidTimeZone(zone: string): boolean {
  if (!zone.trim()) return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: zone });
    return true;
  } catch {
    return false;
  }
}

const PARTS = ["year", "month", "day", "hour", "minute", "second"] as const;
type Fields = Record<(typeof PARTS)[number], number>;

/** Wall-clock fields of an instant as seen in `zone`. */
function zonedFields(ms: number, zone: string): Fields {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(new Date(ms));
  const out = {} as Fields;
  for (const name of PARTS) {
    out[name] = Number(parts.find((p) => p.type === name)?.value);
  }
  return out;
}

/** Milliseconds `zone` is ahead of UTC at the given instant. */
function offsetMs(ms: number, zone: string): number {
  const f = zonedFields(ms, zone);
  return Date.UTC(f.year, f.month - 1, f.day, f.hour, f.minute, f.second) - ms;
}

const DAY_MS = 86_400_000;

/**
 * The UTC instant (ISO string) for a wall-clock time in an IANA zone, so the DST
 * rules of that date apply. `local` is "YYYY-MM-DDTHH:mm", as a datetime-local
 * input gives. A time skipped by a spring-forward resolves with the offset in
 * force before the change, a repeated one to its first occurrence: the same
 * choices the backend makes. Returns null for unparseable input.
 */
export function zonedToUtc(local: string, zone: string): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local);
  if (!m || !isValidTimeZone(zone)) return null;
  const want = m.slice(1).map(Number);
  const [y, mo, d, h, mi] = want;
  const asUtc = Date.UTC(y, mo - 1, d, h, mi);
  if (Number.isNaN(asUtc)) return null;
  // The offsets a day before and after cover any single transition near the date.
  const guesses = [asUtc - DAY_MS, asUtc + DAY_MS].map(
    (probe) => asUtc - offsetMs(probe, zone)
  );
  const real = guesses.filter((g) => {
    const f = zonedFields(g, zone);
    return [f.year, f.month, f.day, f.hour, f.minute].every((v, i) => v === want[i]);
  });
  const instant = real.length > 0 ? Math.min(...real) : guesses[0];
  return new Date(instant).toISOString();
}

/** "YYYY-MM-DDTHH:mm" for a datetime-local input: the instant as seen in `zone`. */
export function utcToZonedLocal(iso: string, zone: string): string {
  const ms = new Date(iso).getTime();
  if (Number.isNaN(ms) || !isValidTimeZone(zone)) return "";
  const f = zonedFields(ms, zone);
  const p = (n: number, width = 2) => String(n).padStart(width, "0");
  return `${p(f.year, 4)}-${p(f.month)}-${p(f.day)}T${p(f.hour)}:${p(f.minute)}`;
}

/** e.g. "Wed, Mar 4, 2:00 PM EST", in the interview's own zone. */
export function formatInterviewTime(iso: string, zone: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
    timeZone: isValidTimeZone(zone) ? zone : "UTC",
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(date);
}
