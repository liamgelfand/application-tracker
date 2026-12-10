import { useState } from "react";
import type { InterviewInput, InterviewKind } from "../api/types";
import {
  INTERVIEW_KINDS,
  isValidTimeZone,
  timeZoneOptions,
  zonedToUtc,
} from "../lib/interviews";

export interface InterviewDraft {
  /** "YYYY-MM-DDTHH:mm", read in `timezone`. */
  local: string;
  timezone: string;
  duration: string;
  kind: InterviewKind;
  location: string;
  videoLink: string;
  notes: string;
}

interface Props {
  initial: InterviewDraft;
  submitLabel: string;
  pending?: boolean;
  error?: string | null;
  onSubmit: (input: InterviewInput) => void;
  onCancel?: () => void;
  cancelLabel?: string;
}

const ZONES = timeZoneOptions();

/** Validates the draft and builds the API payload, or returns an error message. */
export function buildInput(d: InterviewDraft): InterviewInput | string {
  if (!d.local) return "Pick a date and time.";
  if (!isValidTimeZone(d.timezone)) return "Enter a valid timezone, e.g. America/New_York.";
  const scheduled = zonedToUtc(d.local, d.timezone);
  if (!scheduled) return "That date and time isn't valid.";
  const minutes = Number(d.duration);
  if (!Number.isInteger(minutes) || minutes < 5 || minutes > 1440) {
    return "Duration must be between 5 and 1440 minutes.";
  }
  const link = d.videoLink.trim();
  if (link && !/^https?:\/\/\S+$/i.test(link)) return "The video link must start with http(s)://.";
  return {
    scheduled_at: scheduled,
    timezone: d.timezone,
    duration_minutes: minutes,
    kind: d.kind,
    location: d.location.trim() || null,
    video_link: link || null,
    notes: d.notes.trim() || null,
  };
}

export default function InterviewForm({
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onCancel,
  cancelLabel = "Cancel",
}: Props) {
  const [d, setD] = useState(initial);
  const [problem, setProblem] = useState<string | null>(null);
  const set = (patch: Partial<InterviewDraft>) => setD((prev) => ({ ...prev, ...patch }));

  const submit = () => {
    const built = buildInput(d);
    if (typeof built === "string") {
      setProblem(built);
      return;
    }
    setProblem(null);
    onSubmit(built);
  };

  const shown = problem ?? error;
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="row" style={{ gap: 10 }}>
        <div className="field" style={{ flex: 2, margin: 0 }}>
          <label htmlFor="iv-when">Date and time</label>
          <input
            id="iv-when"
            type="datetime-local"
            value={d.local}
            onChange={(e) => set({ local: e.target.value })}
          />
        </div>
        <div className="field" style={{ flex: 2, margin: 0 }}>
          <label htmlFor="iv-zone">Timezone</label>
          <input
            id="iv-zone"
            list="iv-zones"
            value={d.timezone}
            onChange={(e) => set({ timezone: e.target.value })}
          />
          <datalist id="iv-zones">
            {ZONES.map((z) => (
              <option key={z} value={z} />
            ))}
          </datalist>
        </div>
      </div>
      <div className="row" style={{ gap: 10 }}>
        <div className="field" style={{ flex: 1, margin: 0 }}>
          <label htmlFor="iv-kind">Type</label>
          <select
            id="iv-kind"
            value={d.kind}
            onChange={(e) => set({ kind: e.target.value as InterviewKind })}
          >
            {INTERVIEW_KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field" style={{ flex: 1, margin: 0 }}>
          <label htmlFor="iv-duration">Minutes</label>
          <input
            id="iv-duration"
            type="number"
            value={d.duration}
            onChange={(e) => set({ duration: e.target.value })}
          />
        </div>
      </div>
      <div className="field" style={{ margin: 0 }}>
        <label htmlFor="iv-location">Location</label>
        <input
          id="iv-location"
          value={d.location}
          maxLength={255}
          onChange={(e) => set({ location: e.target.value })}
        />
      </div>
      <div className="field" style={{ margin: 0 }}>
        <label htmlFor="iv-link">Video link</label>
        <input
          id="iv-link"
          value={d.videoLink}
          maxLength={1024}
          onChange={(e) => set({ videoLink: e.target.value })}
        />
      </div>
      <div className="field" style={{ margin: 0 }}>
        <label htmlFor="iv-notes">Notes</label>
        <textarea
          id="iv-notes"
          rows={2}
          value={d.notes}
          onChange={(e) => set({ notes: e.target.value })}
        />
      </div>
      {shown && <div className="alert alert-error">{shown}</div>}
      <div className="modal-actions">
        {onCancel && (
          <button className="btn-secondary" onClick={onCancel}>
            {cancelLabel}
          </button>
        )}
        <button className="btn-primary" disabled={pending} onClick={submit}>
          {submitLabel}
        </button>
      </div>
    </div>
  );
}
