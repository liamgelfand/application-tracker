import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";

interface Props {
  applicationId: number;
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      className="btn-ghost"
      aria-label={label}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
        } catch {
          setCopied(false);
        }
      }}
    >
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

/** Keyword gaps, bullet rewrites and a cover-letter draft for one application. Copy only. */
export default function ResumeTailoringPanel({ applicationId }: Props) {
  const tailor = useMutation({ mutationFn: () => api.tailorResume(applicationId) });
  const r = tailor.data;

  return (
    <div className="card">
      <div className="flex-between" style={{ marginBottom: 10 }}>
        <strong>Tailor resume</strong>
        <button
          className="btn-secondary"
          disabled={tailor.isPending}
          onClick={() => tailor.mutate()}
        >
          {r ? "Regenerate" : "Generate suggestions"}
        </button>
      </div>

      {!r && !tailor.isPending && !tailor.isError && (
        <p className="muted" style={{ margin: 0 }}>
          Compare your base resume with this posting. Suggestions are for you to
          copy; nothing is changed or sent.
        </p>
      )}
      {tailor.isPending && <p className="muted">Working…</p>}
      {tailor.isError && (
        <div className="alert alert-error">
          {(tailor.error as Error).message}{" "}
          <Link to="/settings">Open Settings</Link>
        </div>
      )}

      {r && (
        <div className="stack" style={{ gap: 14 }}>
          {r.note && <div className="alert alert-info">{r.note}</div>}

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>
              Missing from your resume
            </div>
            {r.missing_keywords.length === 0 ? (
              <span>Nothing obvious — your resume covers the posting's key terms.</span>
            ) : (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {r.missing_keywords.map((k) => (
                  <span key={k} className="badge">
                    {k}
                  </span>
                ))}
              </div>
            )}
            <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>
              Only add a term if it is true of your experience.
            </p>
          </div>

          {r.matched_keywords.length > 0 && (
            <div>
              <div className="muted" style={{ marginBottom: 6 }}>
                Already covered
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {r.matched_keywords.map((k) => (
                  <span key={k} className="badge">
                    {k}
                  </span>
                ))}
              </div>
            </div>
          )}

          {r.bullet_suggestions.length > 0 && (
            <div>
              <div className="muted" style={{ marginBottom: 6 }}>
                Bullet rewrites
              </div>
              <div className="stack">
                {r.bullet_suggestions.map((b, i) => (
                  <div key={i}>
                    <div className="muted" style={{ textDecoration: "line-through" }}>
                      {b.original}
                    </div>
                    <div className="flex-between" style={{ alignItems: "flex-start" }}>
                      <span>{b.suggested}</span>
                      <CopyButton text={b.suggested} label={`Copy rewrite ${i + 1}`} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {r.cover_letter && (
            <div>
              <div className="flex-between" style={{ marginBottom: 6 }}>
                <span className="muted">Cover letter draft</span>
                <CopyButton text={r.cover_letter} label="Copy cover letter" />
              </div>
              <div style={{ whiteSpace: "pre-wrap" }}>{r.cover_letter}</div>
            </div>
          )}

          {r.source === "llm" && (
            <p className="muted" style={{ fontSize: 12, margin: 0 }}>
              AI-written: check every line against what you have actually done
              before using it.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
