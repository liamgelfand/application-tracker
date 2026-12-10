import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Interview } from "../api/types";
import {
  browserTimeZone,
  formatInterviewTime,
  kindLabel,
  utcToZonedLocal,
} from "../lib/interviews";
import InterviewForm, { type InterviewDraft } from "./InterviewForm";

interface Props {
  applicationId: number;
}

function blankDraft(): InterviewDraft {
  return {
    local: "",
    timezone: browserTimeZone(),
    duration: "60",
    kind: "video",
    location: "",
    videoLink: "",
    notes: "",
  };
}

function draftFor(i: Interview): InterviewDraft {
  return {
    local: utcToZonedLocal(i.scheduled_at, i.timezone),
    timezone: i.timezone,
    duration: String(i.duration_minutes),
    kind: i.kind,
    location: i.location ?? "",
    videoLink: i.video_link ?? "",
    notes: i.notes ?? "",
  };
}

/** Interviews scheduled for one application, with .ics download. */
export default function InterviewsPanel({ applicationId }: Props) {
  const queryClient = useQueryClient();
  // "new" = adding, a number = editing that interview, null = form closed
  const [editing, setEditing] = useState<"new" | number | null>(null);

  const { data: interviews = [] } = useQuery({
    queryKey: ["interviews", applicationId],
    queryFn: () => api.listApplicationInterviews(applicationId),
  });

  const done = () => {
    setEditing(null);
    queryClient.invalidateQueries({ queryKey: ["interviews"] });
  };
  const save = useMutation({
    mutationFn: (input: Parameters<typeof api.createInterview>[1]) =>
      typeof editing === "number"
        ? api.updateInterview(editing, input)
        : api.createInterview(applicationId, input),
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.deleteInterview(id),
    onSuccess: done,
  });

  const current = typeof editing === "number" ? interviews.find((i) => i.id === editing) : null;

  return (
    <div className="card">
      <div className="flex-between" style={{ marginBottom: 10 }}>
        <strong>Interviews</strong>
        {editing === null && (
          <button className="btn-secondary" onClick={() => setEditing("new")}>
            Add interview
          </button>
        )}
      </div>

      {interviews.length === 0 && editing === null && (
        <p className="muted" style={{ margin: 0 }}>
          No interviews scheduled.
        </p>
      )}

      <div className="stack">
        {interviews.map((i) => (
          <div key={i.id} className="flex-between" style={{ alignItems: "flex-start" }}>
            <span style={{ minWidth: 0 }}>
              <strong>{formatInterviewTime(i.scheduled_at, i.timezone)}</strong>
              <span className="muted">
                {" "}
                · {kindLabel(i.kind)} · {i.duration_minutes} min
              </span>
              {i.location && <div className="muted">{i.location}</div>}
              {i.video_link && (
                <div>
                  <a href={i.video_link} target="_blank" rel="noreferrer">
                    Join link
                  </a>
                </div>
              )}
              {i.notes && (
                <div className="muted" style={{ whiteSpace: "pre-wrap" }}>
                  {i.notes}
                </div>
              )}
            </span>
            <span style={{ display: "flex", gap: 6 }}>
              <a className="btn-ghost" href={api.interviewIcsUrl(i.id)} download>
                Add to calendar
              </a>
              <button className="btn-ghost" onClick={() => setEditing(i.id)}>
                Edit
              </button>
              <button
                className="btn-ghost"
                aria-label={`Delete interview ${formatInterviewTime(i.scheduled_at, i.timezone)}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(i.id)}
              >
                Delete
              </button>
            </span>
          </div>
        ))}
      </div>

      {editing !== null && (
        <div style={{ marginTop: 12 }}>
          <InterviewForm
            key={String(editing)}
            initial={current ? draftFor(current) : blankDraft()}
            submitLabel={current ? "Save" : "Add"}
            pending={save.isPending}
            error={(save.error as Error | null)?.message}
            onSubmit={(input) => save.mutate(input)}
            onCancel={() => setEditing(null)}
          />
        </div>
      )}
      {remove.error && (
        <div className="alert alert-error" style={{ marginTop: 10 }}>
          {(remove.error as Error).message}
        </div>
      )}
    </div>
  );
}
