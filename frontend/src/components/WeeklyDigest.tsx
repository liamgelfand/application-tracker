import { Link } from "react-router-dom";
import type { Digest } from "../api/types";
import { STATUS_LABELS } from "../lib/statuses";

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="digest-stat">
      <span className="digest-value">{value}</span>
      <span className="muted">{label}</span>
    </div>
  );
}

export default function WeeklyDigest({ digest }: { digest: Digest }) {
  const changes = digest.recent_changes.slice(0, 5);
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div className="flex-between" style={{ marginBottom: 10 }}>
        <strong>Last 7 days</strong>
        <span className="muted" style={{ fontSize: 12 }}>
          {new Date(digest.period_start).toLocaleDateString()} –{" "}
          {new Date(digest.period_end).toLocaleDateString()}
        </span>
      </div>
      <div className="digest-stats">
        <Stat label="New applications" value={digest.new_applications} />
        <Stat label="Status changes" value={digest.status_changes} />
        <Stat label="Online assessments" value={digest.online_assessments} />
        <Stat label="Phone screens" value={digest.phone_screens} />
        <Stat label="Interviews" value={digest.interviews} />
        <Stat label="Offers" value={digest.offers} />
        <Stat label="Newly ghosted" value={digest.newly_ghosted} />
      </div>
      {(digest.pending_review > 0 || digest.follow_ups_due > 0) && (
        <div style={{ marginTop: 10, fontSize: 13 }}>
          {digest.pending_review > 0 && (
            <Link to="/review" style={{ marginRight: 14 }}>
              {digest.pending_review} waiting in the review queue →
            </Link>
          )}
          {digest.follow_ups_due > 0 && (
            <Link to="/follow-ups">
              {digest.follow_ups_due} follow-up
              {digest.follow_ups_due === 1 ? "" : "s"} due →
            </Link>
          )}
        </div>
      )}
      {changes.length > 0 && (
        <ul className="digest-changes">
          {changes.map((c, i) => (
            <li key={`${c.application_id}-${c.created_at}-${i}`}>
              <Link to={`/applications/${c.application_id}`}>{c.company}</Link>{" "}
              <span className="muted">
                {c.from_status ? STATUS_LABELS[c.from_status] : "—"} →{" "}
                {c.to_status ? STATUS_LABELS[c.to_status] : "—"}
                {c.source === "system" ? " (automatic)" : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
