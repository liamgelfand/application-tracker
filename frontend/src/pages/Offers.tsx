import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import {
  DEFAULT_WEIGHTS,
  MAX_WEIGHT,
  WEIGHTS_KEY,
  type Weights,
  deadlineLabel,
  formatMoney,
  isOpen,
  parseWeights,
  scoreOffers,
  statusLabel,
  workModeLabel,
} from "../lib/offers";

const WEIGHT_LABELS: { key: keyof Weights; label: string }[] = [
  { key: "total", label: "First-year total comp" },
  { key: "base", label: "Base salary" },
  { key: "pto", label: "PTO" },
  { key: "flexibility", label: "Remote flexibility" },
];

export default function Offers() {
  const { data: offers = [], isLoading } = useQuery({
    queryKey: ["offers"],
    queryFn: () => api.listOffers(),
  });
  const [weights, setWeights] = useState<Weights>(() =>
    parseWeights(localStorage.getItem(WEIGHTS_KEY))
  );
  useEffect(() => {
    localStorage.setItem(WEIGHTS_KEY, JSON.stringify(weights));
  }, [weights]);

  const scores = scoreOffers(offers, weights);
  const ranked = [...offers].sort(
    (a, b) => (scores.get(b.id) ?? 0) - (scores.get(a.id) ?? 0) || a.id - b.id
  );

  const rows: { label: string; cell: (o: (typeof offers)[number]) => React.ReactNode }[] = [
    { label: "Status", cell: (o) => statusLabel(o.status) },
    {
      label: "Decision deadline",
      cell: (o) =>
        o.deadline ? (
          <span style={isOpen(o.status) ? undefined : { opacity: 0.6 }}>
            {o.deadline}
            {isOpen(o.status) && <div className="muted">{deadlineLabel(o.deadline)}</div>}
          </span>
        ) : (
          "—"
        ),
    },
    { label: "Base salary", cell: (o) => formatMoney(o.base_salary) },
    { label: "Annual bonus", cell: (o) => formatMoney(o.bonus) },
    {
      label: "Equity (per year)",
      cell: (o) => (
        <>
          {formatMoney(Math.round(o.equity / o.equity_vest_years))}
          <div className="muted">
            {formatMoney(o.equity)} over {o.equity_vest_years} yr
          </div>
        </>
      ),
    },
    { label: "Sign-on", cell: (o) => formatMoney(o.sign_on) },
    {
      label: "First-year total",
      cell: (o) => <strong>{formatMoney(o.first_year_total)}</strong>,
    },
    { label: "PTO days", cell: (o) => o.pto_days ?? "—" },
    {
      label: "Location",
      cell: (o) => [o.location, o.work_mode ? workModeLabel(o.work_mode) : null]
        .filter(Boolean)
        .join(" · ") || "—",
    },
    { label: "Start date", cell: (o) => o.start_date ?? "—" },
    {
      label: "Benefits",
      cell: (o) => (
        <span style={{ whiteSpace: "pre-wrap" }}>{o.benefits_notes ?? "—"}</span>
      ),
    },
  ];

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Offers</h1>
      </div>

      {!isLoading && offers.length === 0 && (
        <div className="card">
          <p className="muted" style={{ margin: 0 }}>
            No offers yet. Add one from an application's detail page.
          </p>
        </div>
      )}

      {offers.length > 0 && (
        <>
          <div className="card" style={{ marginBottom: 14 }}>
            <div className="flex-between" style={{ marginBottom: 10 }}>
              <strong>What matters to you</strong>
              <button className="btn-ghost" onClick={() => setWeights({ ...DEFAULT_WEIGHTS })}>
                Reset
              </button>
            </div>
            <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
              {WEIGHT_LABELS.map(({ key, label }) => (
                <div key={key} className="field" style={{ flex: 1, minWidth: 160, margin: 0 }}>
                  <label htmlFor={`w-${key}`}>
                    {label}: {weights[key]}
                  </label>
                  <input
                    id={`w-${key}`}
                    type="range"
                    min={0}
                    max={MAX_WEIGHT}
                    step={1}
                    value={weights[key]}
                    onChange={(e) => setWeights({ ...weights, [key]: Number(e.target.value) })}
                  />
                </div>
              ))}
            </div>
          </div>

          <div className="card" style={{ overflowX: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th />
                  {ranked.map((o) => (
                    <th key={o.id}>
                      <Link to={`/applications/${o.application_id}`}>{o.company}</Link>
                      <div className="muted" style={{ fontWeight: "normal" }}>
                        {o.title}
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>
                    <strong>Score</strong>
                  </td>
                  {ranked.map((o) => (
                    <td key={o.id}>
                      <strong>{scores.get(o.id) ?? 0}</strong>
                      <span className="muted"> / 100</span>
                    </td>
                  ))}
                </tr>
                {rows.map((row) => (
                  <tr key={row.label}>
                    <td className="muted">{row.label}</td>
                    {ranked.map((o) => (
                      <td key={o.id}>{row.cell(o)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
