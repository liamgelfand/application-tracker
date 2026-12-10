import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { ContactInput } from "../api/types";
import { RELATIONSHIPS } from "../lib/contacts";
import Modal from "../components/Modal";
import StatusBadge from "../components/StatusBadge";
import { ContactForm } from "./Contacts";

export default function ContactDetail() {
  const { id } = useParams();
  const contactId = Number(id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [pickId, setPickId] = useState("");
  const [relationship, setRelationship] = useState<string>("recruiter");

  const { data: contact, isLoading, error } = useQuery({
    queryKey: ["contact", contactId],
    queryFn: () => api.getContact(contactId),
    enabled: Number.isFinite(contactId),
  });
  const { data: apps = [] } = useQuery({
    queryKey: ["applications", "all"],
    queryFn: () => api.listApplications(),
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["contact", contactId] });
    queryClient.invalidateQueries({ queryKey: ["contacts"] });
    queryClient.invalidateQueries({ queryKey: ["applicationContacts"] });
  };

  const update = useMutation({
    mutationFn: (d: ContactInput) => api.updateContact(contactId, d),
    onSuccess: () => {
      setEditing(false);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => api.deleteContact(contactId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["contacts"] });
      queryClient.invalidateQueries({ queryKey: ["applicationContacts"] });
      navigate("/contacts");
    },
  });
  const link = useMutation({
    mutationFn: () => api.linkContact(contactId, Number(pickId), relationship),
    onSuccess: () => {
      setPickId("");
      refresh();
    },
  });
  const unlink = useMutation({
    mutationFn: (applicationId: number) => api.unlinkContact(contactId, applicationId),
    onSuccess: refresh,
  });

  if (isLoading) return <p className="muted">Loading…</p>;
  if (error || !contact) {
    return (
      <div>
        <div className="alert alert-error">
          {(error as Error | null)?.message ?? "Contact not found"}
        </div>
        <Link to="/contacts">Back to contacts</Link>
      </div>
    );
  }

  const linkedIds = new Set(contact.applications.map((a) => a.application_id));
  const available = apps.filter((a) => !linkedIds.has(a.id));
  const actionError = (link.error || unlink.error || remove.error) as Error | null;

  return (
    <div>
      <div className="page-header">
        <div>
          <Link to="/contacts" className="muted">
            ← Contacts
          </Link>
          <h1 className="page-title" style={{ marginTop: 6 }}>
            {contact.name}
          </h1>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn-secondary" onClick={() => setEditing(true)}>
            Edit
          </button>
          <button
            className="btn-danger"
            disabled={remove.isPending}
            onClick={() => {
              if (window.confirm(`Delete ${contact.name}? Their links are removed too.`)) {
                remove.mutate();
              }
            }}
          >
            Delete
          </button>
        </div>
      </div>

      {actionError && <div className="alert alert-error">{actionError.message}</div>}

      <div className="row" style={{ alignItems: "flex-start" }}>
        <div className="card stack">
          <strong>Details</strong>
          {(
            [
              ["Email", contact.email],
              ["Phone", contact.phone],
              ["Company", contact.company],
              ["Role", contact.role],
            ] as const
          ).map(([label, value]) => (
            <div className="flex-between" key={label}>
              <span className="muted">{label}</span>
              <span>{value ?? "—"}</span>
            </div>
          ))}
          <div className="flex-between">
            <span className="muted">LinkedIn</span>
            {contact.linkedin ? (
              <a href={contact.linkedin} target="_blank" rel="noreferrer">
                Profile
              </a>
            ) : (
              <span>—</span>
            )}
          </div>
          {contact.notes && (
            <p style={{ margin: 0, whiteSpace: "pre-wrap", lineHeight: 1.6 }}>
              {contact.notes}
            </p>
          )}
        </div>

        <div className="card">
          <strong>Applications</strong>
          {contact.applications.length === 0 ? (
            <p className="muted">Not linked to any application.</p>
          ) : (
            <div className="stack" style={{ marginTop: 10 }}>
              {contact.applications.map((a) => (
                <div className="flex-between" key={a.application_id}>
                  <span style={{ minWidth: 0 }}>
                    <Link to={`/applications/${a.application_id}`}>
                      {a.company} — {a.title}
                    </Link>{" "}
                    <span className="muted">· {a.relationship}</span>
                  </span>
                  <span style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <StatusBadge status={a.status} />
                    <button
                      className="btn-ghost"
                      aria-label={`Unlink ${a.company}`}
                      disabled={unlink.isPending}
                      onClick={() => unlink.mutate(a.application_id)}
                    >
                      Unlink
                    </button>
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="row" style={{ gap: 8, marginTop: 14 }}>
            <select
              aria-label="Application to link"
              value={pickId}
              onChange={(e) => setPickId(e.target.value)}
            >
              <option value="">Link an application…</option>
              {available.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.company} — {a.title}
                </option>
              ))}
            </select>
            <input
              aria-label="Relationship"
              list="contact-relationship-options"
              value={relationship}
              onChange={(e) => setRelationship(e.target.value)}
            />
            <datalist id="contact-relationship-options">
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
        </div>
      </div>

      {editing && (
        <Modal title="Edit contact" onClose={() => setEditing(false)}>
          <ContactForm
            initial={contact}
            submitLabel="Save"
            pending={update.isPending}
            error={update.error as Error | null}
            onSubmit={(d) => update.mutate(d)}
            onCancel={() => setEditing(false)}
          />
        </Modal>
      )}
    </div>
  );
}
