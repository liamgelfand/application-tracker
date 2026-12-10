import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { RELATIONSHIPS } from "../lib/contacts";
import FollowUpDraftModal from "./FollowUpDraftModal";

interface Props {
  applicationId: number;
}

/** Contacts linked to one application, plus follow-up email drafting. */
export default function ContactsPanel({ applicationId }: Props) {
  const queryClient = useQueryClient();
  const [pickId, setPickId] = useState("");
  const [relationship, setRelationship] = useState<string>("recruiter");
  // undefined = closed, null = draft without a contact
  const [draftFor, setDraftFor] = useState<number | null | undefined>(undefined);

  const { data: linked = [] } = useQuery({
    queryKey: ["applicationContacts", applicationId],
    queryFn: () => api.listApplicationContacts(applicationId),
  });
  const { data: all } = useQuery({
    queryKey: ["contacts", "all"],
    queryFn: () => api.listContacts({ limit: 200 }),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["applicationContacts", applicationId] });
    queryClient.invalidateQueries({ queryKey: ["contacts"] });
    queryClient.invalidateQueries({ queryKey: ["contact"] });
  };

  const link = useMutation({
    mutationFn: () => api.linkContact(Number(pickId), applicationId, relationship),
    onSuccess: () => {
      setPickId("");
      invalidate();
    },
  });
  const unlink = useMutation({
    mutationFn: (contactId: number) => api.unlinkContact(contactId, applicationId),
    onSuccess: invalidate,
  });

  const linkedIds = new Set(linked.map((l) => l.contact.id));
  const available = (all?.items ?? []).filter((c) => !linkedIds.has(c.id));
  const error = (link.error || unlink.error) as Error | null;

  return (
    <div className="card">
      <div className="flex-between" style={{ marginBottom: 10 }}>
        <strong>Contacts</strong>
        <button className="btn-secondary" onClick={() => setDraftFor(null)}>
          Draft follow-up email
        </button>
      </div>

      {linked.length === 0 ? (
        <p className="muted" style={{ margin: "0 0 12px" }}>
          No contacts linked yet.
        </p>
      ) : (
        <div className="stack" style={{ marginBottom: 12 }}>
          {linked.map(({ contact, relationship: rel }) => (
            <div key={contact.id} className="flex-between">
              <span style={{ minWidth: 0 }}>
                <Link to={`/contacts/${contact.id}`}>{contact.name}</Link>{" "}
                <span className="muted">· {rel}</span>
                {contact.email && (
                  <div className="muted" style={{ fontSize: 12 }}>
                    {contact.email}
                  </div>
                )}
              </span>
              <span style={{ display: "flex", gap: 6 }}>
                <button className="btn-ghost" onClick={() => setDraftFor(contact.id)}>
                  Draft email
                </button>
                <button
                  className="btn-ghost"
                  aria-label={`Unlink ${contact.name}`}
                  disabled={unlink.isPending}
                  onClick={() => unlink.mutate(contact.id)}
                >
                  Unlink
                </button>
              </span>
            </div>
          ))}
        </div>
      )}

      <div className="row" style={{ gap: 8 }}>
        <select
          aria-label="Contact to link"
          value={pickId}
          onChange={(e) => setPickId(e.target.value)}
        >
          <option value="">Link a contact…</option>
          {available.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
              {c.company ? ` (${c.company})` : ""}
            </option>
          ))}
        </select>
        <input
          aria-label="Relationship"
          list="relationship-options"
          value={relationship}
          onChange={(e) => setRelationship(e.target.value)}
        />
        <datalist id="relationship-options">
          {RELATIONSHIPS.map((r) => (
            <option key={r} value={r} />
          ))}
        </datalist>
        <button
          className="btn-primary"
          style={{ flex: "0 0 auto" }}
          disabled={!pickId || !relationship.trim() || link.isPending}
          onClick={() => link.mutate()}
        >
          Link
        </button>
      </div>
      {all && available.length === 0 && (
        <p className="muted" style={{ fontSize: 12, margin: "8px 0 0" }}>
          {all.items.length === 0 ? "No contacts yet. " : "All contacts are linked. "}
          <Link to="/contacts">Manage contacts</Link>
        </p>
      )}
      {error && (
        <div className="alert alert-error" style={{ marginTop: 10 }}>
          {error.message}
        </div>
      )}

      {draftFor !== undefined && (
        <FollowUpDraftModal
          applicationId={applicationId}
          contactId={draftFor}
          onClose={() => setDraftFor(undefined)}
        />
      )}
    </div>
  );
}
