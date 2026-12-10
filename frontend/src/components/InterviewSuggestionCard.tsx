import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { ProposedInterview, Suggestion } from "../api/types";
import { asKind, browserTimeZone, formatInterviewTime } from "../lib/interviews";
import InterviewForm, { type InterviewDraft } from "./InterviewForm";

function describe(p: ProposedInterview): string {
  if (p.scheduled_at && p.timezone) return formatInterviewTime(p.scheduled_at, p.timezone);
  return `${p.local.replace("T", " ").slice(0, 16)} (no timezone in email)`;
}

function draftFrom(p: ProposedInterview): InterviewDraft {
  return {
    local: p.local.slice(0, 16),
    timezone: p.timezone ?? browserTimeZone(),
    duration: String(p.duration_minutes ?? 60),
    kind: asKind(p.kind),
    location: "",
    videoLink: p.video_link ?? "",
    notes: "",
  };
}

/** A proposed interview time from an email: pick one, check it, then confirm. */
export default function InterviewSuggestionCard({ suggestion }: { suggestion: Suggestion }) {
  const queryClient = useQueryClient();
  const proposals = suggestion.proposed_interviews ?? [];
  const [picked, setPicked] = useState(0);
  const [applicationId, setApplicationId] = useState(
    suggestion.application_id ? String(suggestion.application_id) : ""
  );

  const { data: applications = [] } = useQuery({
    queryKey: ["applications", "all"],
    queryFn: () => api.listApplications(),
    enabled: suggestion.application_id == null,
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["suggestions"] });
    queryClient.invalidateQueries({ queryKey: ["interviews"] });
  };
  const confirm = useMutation({
    mutationFn: (input: Parameters<typeof api.confirmInterviewSuggestion>[1]) =>
      api.confirmInterviewSuggestion(suggestion.id, input),
    onSuccess: invalidate,
  });
  const dismiss = useMutation({
    mutationFn: () => api.rejectSuggestion(suggestion.id),
    onSuccess: invalidate,
  });

  return (
    <div className="card">
      <div className="flex-between">
        <span className="badge">Interview time proposed</span>
        <span className="muted" style={{ fontSize: 12 }}>
          Nothing is added until you confirm
        </span>
      </div>
      {suggestion.summary && <p style={{ marginTop: 12 }}>{suggestion.summary}</p>}
      <div className="muted" style={{ fontSize: 12, marginBottom: 10 }}>
        {suggestion.email_subject || "(no subject)"} · {suggestion.email_sender}
      </div>

      {proposals.length > 1 && (
        <div className="stack" style={{ marginBottom: 10 }}>
          {proposals.map((p, i) => (
            <label key={i} className="switch-row" style={{ gap: 8, cursor: "pointer" }}>
              <input
                type="radio"
                name={`proposal-${suggestion.id}`}
                checked={picked === i}
                onChange={() => setPicked(i)}
              />
              {describe(p)}
            </label>
          ))}
        </div>
      )}
      {proposals.length === 1 && (
        <p>
          <strong>{describe(proposals[0])}</strong>
        </p>
      )}

      {suggestion.application_id == null && (
        <div className="field">
          <label htmlFor={`app-${suggestion.id}`}>Application</label>
          <select
            id={`app-${suggestion.id}`}
            value={applicationId}
            onChange={(e) => setApplicationId(e.target.value)}
          >
            <option value="">Choose an application…</option>
            {applications.map((a) => (
              <option key={a.id} value={a.id}>
                {a.company} — {a.title}
              </option>
            ))}
          </select>
        </div>
      )}

      {proposals.length > 0 && (
        <InterviewForm
          key={picked}
          initial={draftFrom(proposals[picked])}
          submitLabel="Confirm interview"
          pending={confirm.isPending || (suggestion.application_id == null && !applicationId)}
          error={(confirm.error as Error | null)?.message}
          onSubmit={(input) =>
            confirm.mutate({
              ...input,
              application_id: applicationId ? Number(applicationId) : null,
            })
          }
          cancelLabel="Dismiss"
          onCancel={() => dismiss.mutate()}
        />
      )}
    </div>
  );
}
