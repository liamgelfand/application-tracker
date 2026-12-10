import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { formatInterviewTime, kindLabel } from "../lib/interviews";

/** Dashboard list of the next interviews, with the combined calendar download. */
export default function UpcomingInterviews() {
  const { data: interviews = [] } = useQuery({
    queryKey: ["interviews", "upcoming"],
    queryFn: () => api.listUpcomingInterviews(5),
  });
  if (interviews.length === 0) return null;

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div className="flex-between" style={{ marginBottom: 10 }}>
        <strong>Upcoming interviews</strong>
        <a href={api.interviewCalendarUrl()} download>
          Download calendar (.ics)
        </a>
      </div>
      <div className="stack">
        {interviews.map((i) => (
          <div key={i.id} className="flex-between">
            <span>
              <Link to={`/applications/${i.application_id}`}>{i.company}</Link>
              <span className="muted"> · {i.title} · {kindLabel(i.kind)}</span>
            </span>
            <span>{formatInterviewTime(i.scheduled_at, i.timezone)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
