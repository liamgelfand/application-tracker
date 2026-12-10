import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import type {
  ApplicationDetail,
  ResearchField,
  ResearchProposal,
} from "../api/types";

const FIELD_LABELS: Record<ResearchField, string> = {
  title: "Title",
  location: "Location",
  salary: "Salary",
  skills: "Skills",
  description: "Description",
  url: "Listing URL",
};

interface Props {
  app: ApplicationDetail;
  onApplied: (app: ApplicationDetail) => void;
}

/** Fetch the job listing and let the user pick which fields to fill. */
export default function ResearchPanel({ app, onApplied }: Props) {
  const [url, setUrl] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [proposal, setProposal] = useState<ResearchProposal | null>(null);
  const [selected, setSelected] = useState<Set<ResearchField>>(new Set());

  const research = useMutation({
    mutationFn: () => api.researchApplication(app.id, url.trim(), overwrite),
    onSuccess: (data) => {
      setProposal(data);
      // Pre-tick only fields that are empty today; overwrites stay opt-in.
      setSelected(
        new Set(data.diff.filter((d) => !d.overwrites).map((d) => d.field))
      );
    },
  });

  const apply = useMutation({
    mutationFn: (p: ResearchProposal) => {
      const fields: Record<string, string> = {};
      let replaces = false;
      for (const d of p.diff) {
        if (!selected.has(d.field)) continue;
        fields[d.field] = d.proposed;
        replaces ||= d.overwrites;
      }
      return api.applyResearch(app.id, fields, replaces, p.source_url);
    },
    onSuccess: (updated) => {
      setProposal(null);
      onApplied(updated);
    },
  });

  const toggle = (field: ResearchField) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(field)) next.delete(field);
      else next.add(field);
      return next;
    });

  const error = (research.error || apply.error) as Error | null;

  return (
    <div className="card">
      <strong>Research this listing</strong>
      <p className="muted" style={{ fontSize: 13, margin: "6px 0 12px" }}>
        Fetch the job posting and fill in missing details. Nothing changes
        until you apply.
      </p>
      <input
        type="url"
        aria-label="Listing URL"
        placeholder={app.url || "Paste the job listing URL"}
        value={url}
        onChange={(e) => setUrl(e.target.value)}
      />
      <label
        className="switch-row"
        style={{ gap: 8, marginTop: 10, cursor: "pointer", fontSize: 13 }}
      >
        <input
          type="checkbox"
          checked={overwrite}
          onChange={(e) => setOverwrite(e.target.checked)}
        />
        <span>Also suggest replacing fields I already filled</span>
      </label>
      <button
        className="btn-primary"
        style={{ marginTop: 12, width: "100%" }}
        disabled={(!url.trim() && !app.url) || research.isPending}
        onClick={() => {
          apply.reset();
          research.mutate();
        }}
      >
        {research.isPending ? "Researching..." : "Research this listing"}
      </button>

      {error && (
        <div className="alert alert-error" style={{ marginTop: 12 }}>
          {error.message}
        </div>
      )}

      {proposal && (
        <div style={{ marginTop: 14 }}>
          <div className="muted" style={{ fontSize: 12, marginBottom: 10 }}>
            From{" "}
            <a href={proposal.source_url} target="_blank" rel="noreferrer">
              {proposal.source_url}
            </a>
          </div>
          {proposal.diff.length === 0 ? (
            <div className="alert alert-info">
              Nothing new to fill from this listing.
            </div>
          ) : (
            <div className="stack">
              {proposal.diff.map((d) => (
                <label
                  key={d.field}
                  className="switch-row"
                  style={{ alignItems: "flex-start", gap: 8, cursor: "pointer" }}
                >
                  <input
                    type="checkbox"
                    checked={selected.has(d.field)}
                    onChange={() => toggle(d.field)}
                    style={{ marginTop: 3 }}
                  />
                  <span style={{ minWidth: 0 }}>
                    <strong>{FIELD_LABELS[d.field]}</strong>
                    {d.overwrites && (
                      <span className="pill-source" style={{ marginLeft: 6 }}>
                        replaces your value
                      </span>
                    )}
                    {d.current && (
                      <div
                        className="muted"
                        style={{ textDecoration: "line-through", fontSize: 13 }}
                      >
                        {d.current}
                      </div>
                    )}
                    <div style={{ fontSize: 13, overflowWrap: "anywhere" }}>
                      {d.proposed}
                    </div>
                  </span>
                </label>
              ))}
            </div>
          )}
          <div
            style={{
              display: "flex",
              gap: 8,
              justifyContent: "flex-end",
              marginTop: 12,
            }}
          >
            <button className="btn-secondary" onClick={() => setProposal(null)}>
              Cancel
            </button>
            {proposal.diff.length > 0 && (
              <button
                className="btn-primary"
                disabled={selected.size === 0 || apply.isPending}
                onClick={() => apply.mutate(proposal)}
              >
                {apply.isPending ? "Applying..." : "Apply selected"}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
