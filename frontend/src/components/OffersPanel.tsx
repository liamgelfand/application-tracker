import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Offer, OfferInput, OfferStatus, WorkMode } from "../api/types";
import {
  OFFER_STATUSES,
  WORK_MODES,
  deadlineLabel,
  formatMoney,
  isOpen,
  statusLabel,
  workModeLabel,
} from "../lib/offers";

interface Props {
  applicationId: number;
}

export interface Draft {
  base: string;
  bonus: string;
  equity: string;
  vestYears: string;
  signOn: string;
  pto: string;
  benefits: string;
  location: string;
  workMode: WorkMode | "";
  startDate: string;
  deadline: string;
  status: OfferStatus;
}

const BLANK: Draft = {
  base: "",
  bonus: "",
  equity: "",
  vestYears: "4",
  signOn: "",
  pto: "",
  benefits: "",
  location: "",
  workMode: "",
  startDate: "",
  deadline: "",
  status: "pending",
};

function draftFor(o: Offer): Draft {
  return {
    base: String(o.base_salary),
    bonus: String(o.bonus),
    equity: String(o.equity),
    vestYears: String(o.equity_vest_years),
    signOn: String(o.sign_on),
    pto: o.pto_days === null ? "" : String(o.pto_days),
    benefits: o.benefits_notes ?? "",
    location: o.location ?? "",
    workMode: o.work_mode ?? "",
    startDate: o.start_date ?? "",
    deadline: o.deadline ?? "",
    status: o.status,
  };
}

const MAX_MONEY = 100_000_000;

function money(label: string, raw: string): number | string {
  if (raw.trim() === "") return 0;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < 0 || n > MAX_MONEY) {
    return `${label} must be a whole number of 0 or more.`;
  }
  return n;
}

/** Validates the draft and builds the API payload, or returns an error message. */
export function buildOffer(d: Draft): OfferInput | string {
  const base = money("Base salary", d.base);
  const bonus = money("Bonus", d.bonus);
  const equity = money("Equity", d.equity);
  const signOn = money("Sign-on", d.signOn);
  for (const v of [base, bonus, equity, signOn]) if (typeof v === "string") return v;
  const vest = Number(d.vestYears);
  if (!Number.isInteger(vest) || vest < 1 || vest > 10) {
    return "Vesting years must be between 1 and 10.";
  }
  let pto: number | null = null;
  if (d.pto.trim() !== "") {
    pto = Number(d.pto);
    if (!Number.isInteger(pto) || pto < 0 || pto > 365) {
      return "PTO days must be between 0 and 365.";
    }
  }
  return {
    base_salary: base as number,
    bonus: bonus as number,
    equity: equity as number,
    equity_vest_years: vest,
    sign_on: signOn as number,
    pto_days: pto,
    benefits_notes: d.benefits.trim() || null,
    location: d.location.trim() || null,
    work_mode: d.workMode || null,
    start_date: d.startDate || null,
    deadline: d.deadline || null,
    status: d.status,
  };
}

function OfferForm({
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onCancel,
}: {
  initial: Draft;
  submitLabel: string;
  pending: boolean;
  error?: string | null;
  onSubmit: (input: OfferInput) => void;
  onCancel: () => void;
}) {
  const [d, setD] = useState(initial);
  const [problem, setProblem] = useState<string | null>(null);
  const set = (patch: Partial<Draft>) => setD((prev) => ({ ...prev, ...patch }));

  const submit = () => {
    const built = buildOffer(d);
    if (typeof built === "string") {
      setProblem(built);
      return;
    }
    setProblem(null);
    onSubmit(built);
  };

  const num = (id: string, label: string, key: keyof Draft) => (
    <div className="field" style={{ flex: 1, margin: 0 }}>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        min={0}
        value={d[key]}
        onChange={(e) => set({ [key]: e.target.value })}
      />
    </div>
  );

  const shown = problem ?? error;
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="row" style={{ gap: 10 }}>
        {num("of-base", "Base salary", "base")}
        {num("of-bonus", "Annual bonus", "bonus")}
        {num("of-signon", "Sign-on", "signOn")}
      </div>
      <div className="row" style={{ gap: 10 }}>
        {num("of-equity", "Equity (total grant)", "equity")}
        {num("of-vest", "Vesting years", "vestYears")}
        {num("of-pto", "PTO days", "pto")}
      </div>
      <div className="row" style={{ gap: 10 }}>
        <div className="field" style={{ flex: 2, margin: 0 }}>
          <label htmlFor="of-location">Location</label>
          <input
            id="of-location"
            value={d.location}
            maxLength={255}
            onChange={(e) => set({ location: e.target.value })}
          />
        </div>
        <div className="field" style={{ flex: 1, margin: 0 }}>
          <label htmlFor="of-mode">Work mode</label>
          <select
            id="of-mode"
            value={d.workMode}
            onChange={(e) => set({ workMode: e.target.value as WorkMode | "" })}
          >
            <option value="">—</option>
            {WORK_MODES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="row" style={{ gap: 10 }}>
        <div className="field" style={{ flex: 1, margin: 0 }}>
          <label htmlFor="of-start">Start date</label>
          <input
            id="of-start"
            type="date"
            value={d.startDate}
            onChange={(e) => set({ startDate: e.target.value })}
          />
        </div>
        <div className="field" style={{ flex: 1, margin: 0 }}>
          <label htmlFor="of-deadline">Decision deadline</label>
          <input
            id="of-deadline"
            type="date"
            value={d.deadline}
            onChange={(e) => set({ deadline: e.target.value })}
          />
        </div>
        <div className="field" style={{ flex: 1, margin: 0 }}>
          <label htmlFor="of-status">Status</label>
          <select
            id="of-status"
            value={d.status}
            onChange={(e) => set({ status: e.target.value as OfferStatus })}
          >
            {OFFER_STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="field" style={{ margin: 0 }}>
        <label htmlFor="of-benefits">Benefits notes</label>
        <textarea
          id="of-benefits"
          rows={2}
          value={d.benefits}
          onChange={(e) => set({ benefits: e.target.value })}
        />
      </div>
      {shown && <div className="alert alert-error">{shown}</div>}
      <div className="modal-actions">
        <button className="btn-secondary" onClick={onCancel}>
          Cancel
        </button>
        <button className="btn-primary" disabled={pending} onClick={submit}>
          {submitLabel}
        </button>
      </div>
    </div>
  );
}

/** Offers received for one application. Compare them all on the Offers page. */
export default function OffersPanel({ applicationId }: Props) {
  const queryClient = useQueryClient();
  // "new" = adding, a number = editing that offer, null = form closed
  const [editing, setEditing] = useState<"new" | number | null>(null);

  const { data: offers = [] } = useQuery({
    queryKey: ["offers", applicationId],
    queryFn: () => api.listApplicationOffers(applicationId),
  });

  const done = () => {
    setEditing(null);
    queryClient.invalidateQueries({ queryKey: ["offers"] });
  };
  const save = useMutation({
    mutationFn: (input: OfferInput) =>
      typeof editing === "number"
        ? api.updateOffer(editing, input)
        : api.createOffer(applicationId, input),
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.deleteOffer(id),
    onSuccess: done,
  });

  const current = typeof editing === "number" ? offers.find((o) => o.id === editing) : null;

  return (
    <div className="card">
      <div className="flex-between" style={{ marginBottom: 10 }}>
        <strong>Offers</strong>
        <span style={{ display: "flex", gap: 8 }}>
          {offers.length > 0 && <Link to="/offers">Compare offers</Link>}
          {editing === null && (
            <button className="btn-secondary" onClick={() => setEditing("new")}>
              Add offer
            </button>
          )}
        </span>
      </div>

      {offers.length === 0 && editing === null && (
        <p className="muted" style={{ margin: 0 }}>
          No offers recorded.
        </p>
      )}

      <div className="stack">
        {offers.map((o) => (
          <div key={o.id} className="flex-between" style={{ alignItems: "flex-start" }}>
            <span style={{ minWidth: 0 }}>
              <strong>{formatMoney(o.first_year_total)}</strong>
              <span className="muted">
                {" "}
                first-year · {statusLabel(o.status)} · {workModeLabel(o.work_mode)}
              </span>
              {o.deadline && (
                <div className={isOpen(o.status) ? "" : "muted"}>
                  Decide by {o.deadline}
                  {isOpen(o.status) && ` (${deadlineLabel(o.deadline)})`}
                </div>
              )}
            </span>
            <span style={{ display: "flex", gap: 6 }}>
              <button className="btn-ghost" onClick={() => setEditing(o.id)}>
                Edit
              </button>
              <button
                className="btn-ghost"
                aria-label={`Delete offer ${formatMoney(o.first_year_total)}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(o.id)}
              >
                Delete
              </button>
            </span>
          </div>
        ))}
      </div>

      {editing !== null && (
        <div style={{ marginTop: 12 }}>
          <OfferForm
            key={String(editing)}
            initial={current ? draftFor(current) : BLANK}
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
