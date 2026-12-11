import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { daysUntil, deadlineLabel, urgentOffers } from "../lib/offers";

/** Dashboard highlight for open offers whose decision deadline is near or past. */
export default function OfferDeadlines() {
  const { data: offers = [] } = useQuery({
    queryKey: ["offers"],
    queryFn: () => api.listOffers(),
  });
  const urgent = urgentOffers(offers);
  if (urgent.length === 0) return null;

  return (
    <div className="alert alert-error" style={{ marginBottom: 14 }}>
      <strong>Offer deadlines</strong>
      <div className="stack" style={{ marginTop: 6 }}>
        {urgent.map((o) => (
          <div key={o.id} className="flex-between">
            <span>
              <Link to={`/applications/${o.application_id}`}>{o.company}</Link>
              <span className="muted"> · {o.title}</span>
            </span>
            <span style={daysUntil(o.deadline!) < 0 ? { fontWeight: 600 } : undefined}>
              {deadlineLabel(o.deadline!)}
            </span>
          </div>
        ))}
        <Link to="/offers">Compare offers →</Link>
      </div>
    </div>
  );
}
