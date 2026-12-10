import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import type { FollowUpDraft } from "../api/types";
import { mailtoUrl } from "../lib/mailto";
import Modal from "./Modal";

interface Props {
  applicationId: number;
  contactId?: number | null;
  onClose: () => void;
}

/** Shows a generated follow-up draft to copy or open in a mail client. Never sends. */
export default function FollowUpDraftModal({ applicationId, contactId, onClose }: Props) {
  const [draft, setDraft] = useState<FollowUpDraft | null>(null);
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [copied, setCopied] = useState(false);

  const generate = useMutation({
    mutationFn: () => api.generateFollowUpDraft(applicationId, contactId),
    onSuccess: (d) => {
      setDraft(d);
      setTo(d.to ?? "");
      setSubject(d.subject);
      setBody(d.body);
      setCopied(false);
    },
  });

  // Generate once on open; "Regenerate" is the explicit way to ask again.
  const { mutate } = generate;
  useEffect(() => {
    mutate();
  }, [mutate]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`Subject: ${subject}\n\n${body}`);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <Modal title="Follow-up email draft" onClose={onClose}>
      {generate.isPending && <p className="muted">Drafting…</p>}
      {generate.isError && (
        <div className="alert alert-error">{(generate.error as Error).message}</div>
      )}
      {draft && (
        <div className="stack">
          {draft.note && <div className="alert alert-info">{draft.note}</div>}
          <div className="field">
            <label htmlFor="draft-to">To</label>
            <input id="draft-to" value={to} onChange={(e) => setTo(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="draft-subject">Subject</label>
            <input
              id="draft-subject"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="draft-body">Body</label>
            <textarea
              id="draft-body"
              rows={10}
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
          </div>
          <p className="muted" style={{ fontSize: 12, margin: 0 }}>
            Nothing is sent from here. Copy the text or open it in your mail app and
            review it before sending.
          </p>
        </div>
      )}
      <div className="modal-actions">
        <button
          className="btn-secondary"
          disabled={generate.isPending}
          onClick={() => generate.mutate()}
        >
          Regenerate
        </button>
        {draft && (
          <>
            <button className="btn-secondary" onClick={copy}>
              {copied ? "Copied!" : "Copy"}
            </button>
            <a
              className="btn-primary"
              href={mailtoUrl(to.trim() || null, subject, body)}
              style={{ textDecoration: "none" }}
            >
              Open in mail app
            </a>
          </>
        )}
      </div>
    </Modal>
  );
}
