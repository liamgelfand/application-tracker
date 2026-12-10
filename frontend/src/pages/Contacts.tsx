import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ContactInput, ContactSuggestion } from "../api/types";
import Modal from "../components/Modal";

const PAGE_SIZE = 25;

export function ContactForm({
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onCancel,
}: {
  initial?: ContactInput;
  submitLabel: string;
  pending: boolean;
  error: Error | null;
  onSubmit: (data: ContactInput) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<Record<keyof ContactInput, string>>({
    name: initial?.name ?? "",
    email: initial?.email ?? "",
    phone: initial?.phone ?? "",
    company: initial?.company ?? "",
    role: initial?.role ?? "",
    linkedin: initial?.linkedin ?? "",
    notes: initial?.notes ?? "",
  });
  const set = (key: keyof typeof form) => (value: string) =>
    setForm((f) => ({ ...f, [key]: value }));

  const fields: [keyof typeof form, string][] = [
    ["name", "Name"],
    ["email", "Email"],
    ["phone", "Phone"],
    ["company", "Company"],
    ["role", "Role / title"],
    ["linkedin", "LinkedIn URL"],
  ];

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        // Blank optional fields clear the value on the server.
        const blankToNull = (v: string) => v.trim() || null;
        onSubmit({
          name: form.name.trim(),
          email: blankToNull(form.email),
          phone: blankToNull(form.phone),
          company: blankToNull(form.company),
          role: blankToNull(form.role),
          linkedin: blankToNull(form.linkedin),
          notes: blankToNull(form.notes),
        });
      }}
    >
      {fields.map(([key, label]) => (
        <div className="field" key={key}>
          <label htmlFor={`contact-${key}`}>{label}</label>
          <input
            id={`contact-${key}`}
            value={form[key]}
            required={key === "name"}
            onChange={(e) => set(key)(e.target.value)}
          />
        </div>
      ))}
      <div className="field">
        <label htmlFor="contact-notes">Notes</label>
        <textarea
          id="contact-notes"
          rows={3}
          value={form.notes}
          onChange={(e) => set("notes")(e.target.value)}
        />
      </div>
      {error && <div className="alert alert-error">{error.message}</div>}
      <div className="modal-actions">
        <button type="button" className="btn-secondary" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={pending}>
          {submitLabel}
        </button>
      </div>
    </form>
  );
}

function SuggestionsModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ["contactSuggestions"],
    queryFn: () => api.previewContactSuggestions(),
  });
  const [skipped, setSkipped] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<string | null>(null);

  const confirm = useMutation({
    mutationFn: (items: ContactSuggestion[]) => api.confirmContactSuggestions(items),
    onSuccess: (r) => {
      setResult(`Added ${r.created} contact(s) and ${r.linked} link(s).`);
      queryClient.invalidateQueries({ queryKey: ["contacts"] });
      queryClient.invalidateQueries({ queryKey: ["applicationContacts"] });
      queryClient.invalidateQueries({ queryKey: ["contactSuggestions"] });
    },
  });

  const chosen = (data ?? []).filter((s) => !skipped.has(s.email));
  const toggle = (email: string) =>
    setSkipped((prev) => {
      const next = new Set(prev);
      if (next.has(email)) next.delete(email);
      else next.add(email);
      return next;
    });

  return (
    <Modal title="Suggested contacts" onClose={onClose}>
      <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
        People found on your applications&apos; emails. Nothing is saved until you
        confirm.
      </p>
      {isLoading && <p className="muted">Looking…</p>}
      {error && <div className="alert alert-error">{(error as Error).message}</div>}
      {result && <div className="alert alert-info">{result}</div>}
      {data && data.length === 0 && !result && (
        <p className="muted">No new people found.</p>
      )}
      {!result && data && data.length > 0 && (
        <div className="stack">
          {data.map((s) => (
            <label
              key={s.email}
              className="switch-row"
              style={{ alignItems: "flex-start", gap: 8, cursor: "pointer" }}
            >
              <input
                type="checkbox"
                checked={!skipped.has(s.email)}
                onChange={() => toggle(s.email)}
                style={{ marginTop: 3 }}
              />
              <span style={{ minWidth: 0 }}>
                <strong>{s.name}</strong>{" "}
                <span className="muted">{s.email}</span>
                <div className="muted" style={{ fontSize: 12 }}>
                  {s.existing_contact_id ? "Existing contact · " : ""}
                  {s.application_ids.length} application
                  {s.application_ids.length === 1 ? "" : "s"}
                  {s.company ? ` · ${s.company}` : ""}
                </div>
              </span>
            </label>
          ))}
        </div>
      )}
      {confirm.isError && (
        <div className="alert alert-error" style={{ marginTop: 10 }}>
          {(confirm.error as Error).message}
        </div>
      )}
      <div className="modal-actions">
        <button className="btn-secondary" onClick={onClose}>
          {result ? "Close" : "Cancel"}
        </button>
        {!result && (
          <button
            className="btn-primary"
            disabled={chosen.length === 0 || confirm.isPending}
            onClick={() => confirm.mutate(chosen)}
          >
            Add {chosen.length} selected
          </button>
        )}
      </div>
    </Modal>
  );
}

export default function Contacts() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [adding, setAdding] = useState(false);
  const [suggesting, setSuggesting] = useState(false);

  const { data, isLoading, error } = useQuery({
    queryKey: ["contacts", { search, page }],
    queryFn: () =>
      api.listContacts({ search, limit: PAGE_SIZE, offset: page * PAGE_SIZE }),
  });

  const create = useMutation({
    mutationFn: (d: ContactInput) => api.createContact(d),
    onSuccess: () => {
      setAdding(false);
      queryClient.invalidateQueries({ queryKey: ["contacts"] });
    },
  });

  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Contacts</h1>
          <p className="muted" style={{ margin: 0 }}>
            Recruiters, hiring managers and referrals.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn-secondary" onClick={() => setSuggesting(true)}>
            Find from emails
          </button>
          <button className="btn-primary" onClick={() => setAdding(true)}>
            Add contact
          </button>
        </div>
      </div>

      <div className="toolbar">
        <input
          type="search"
          aria-label="Search contacts"
          placeholder="Search name, email, company…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(0);
          }}
        />
      </div>

      {error && <div className="alert alert-error">{(error as Error).message}</div>}
      {isLoading ? (
        <p className="muted">Loading…</p>
      ) : data && data.items.length === 0 ? (
        <div className="empty">
          {search ? "No contacts match your search." : "No contacts yet."}
        </div>
      ) : (
        data && (
          <div className="card" style={{ padding: 0 }}>
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Company</th>
                  <th>Role</th>
                  <th>Email</th>
                  <th>Applications</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <Link to={`/contacts/${c.id}`}>{c.name}</Link>
                    </td>
                    <td>{c.company ?? "—"}</td>
                    <td>{c.role ?? "—"}</td>
                    <td>{c.email ?? "—"}</td>
                    <td>{c.application_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      )}

      {total > PAGE_SIZE && (
        <div className="flex-between" style={{ marginTop: 14 }}>
          <button
            className="btn-secondary"
            disabled={page === 0}
            onClick={() => setPage((p) => p - 1)}
          >
            Previous
          </button>
          <span className="muted">
            Page {page + 1} of {pages}
          </span>
          <button
            className="btn-secondary"
            disabled={page + 1 >= pages}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </button>
        </div>
      )}

      {adding && (
        <Modal title="Add contact" onClose={() => setAdding(false)}>
          <ContactForm
            submitLabel="Add contact"
            pending={create.isPending}
            error={create.error as Error | null}
            onSubmit={(d) => create.mutate(d)}
            onCancel={() => setAdding(false)}
          />
        </Modal>
      )}
      {suggesting && <SuggestionsModal onClose={() => setSuggesting(false)} />}
    </div>
  );
}
