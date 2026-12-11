import { useEffect, useRef } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api/client";
import { DIGEST_NOTIFIED_KEY, digestSummary, shouldNotifyDigest } from "./lib/digest";
import Dashboard from "./pages/Dashboard";
import AddApplication from "./pages/AddApplication";
import ApplicationDetail from "./pages/ApplicationDetail";
import EditApplication from "./pages/EditApplication";
import Analytics from "./pages/Analytics";
import ReviewQueue from "./pages/ReviewQueue";
import FollowUps from "./pages/FollowUps";
import Offers from "./pages/Offers";
import Contacts from "./pages/Contacts";
import ContactDetail from "./pages/ContactDetail";
import Settings from "./pages/Settings";
import CommandPalette from "./components/CommandPalette";

export function SyncToast() {
  const { data: progress } = useQuery({
    queryKey: ["syncProgress"],
    queryFn: () => api.getSyncProgress(),
    refetchInterval: (q) => (q.state.data?.running ? 700 : 5000),
  });

  // Syncs run in the background, so refresh what they change once one ends.
  // Keyed on the server's finished-run counter rather than seeing `running`
  // flip, so a sync that starts and ends between two polls still refreshes.
  const queryClient = useQueryClient();
  const lastFinished = useRef<number | null>(null);
  const finished = progress?.finished;
  useEffect(() => {
    if (finished === undefined) return;
    if (lastFinished.current !== null && finished !== lastFinished.current) {
      queryClient.invalidateQueries({ queryKey: ["emailAccounts"] });
      queryClient.invalidateQueries({ queryKey: ["suggestions"] });
      queryClient.invalidateQueries({ queryKey: ["applications"] });
    }
    lastFinished.current = finished;
  }, [finished, queryClient]);

  if (!progress) return null;
  if (!progress.running && progress.phase !== "error") return null;

  return (
    <div
      className={`sync-toast ${progress.phase === "error" ? "sync-toast-error" : ""}`}
    >
      {progress.message || (progress.running ? "Syncing inbox…" : "Sync error")}
      {progress.running && progress.total > 0 && (
        <span>
          {" "}
          ({progress.current}/{progress.total})
        </span>
      )}
    </div>
  );
}

function BrandMark() {
  return (
    <svg className="brand-icon" viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="14" fill="#1a1917" />
      <rect x="14" y="37" width="8" height="13" rx="3" fill="#e9e5de" />
      <rect x="29" y="26" width="8" height="24" rx="3" fill="#e9e5de" />
      <rect x="44" y="14" width="8" height="36" rx="3" fill="#c8734a" />
    </svg>
  );
}

function Sidebar() {
  const { data: suggestions } = useQuery({
    queryKey: ["suggestions", "pending"],
    queryFn: () => api.listSuggestions("pending"),
    refetchInterval: 60000,
  });
  const pendingCount = suggestions?.length ?? 0;

  const { data: reminders = [] } = useQuery({
    queryKey: ["reminders"],
    queryFn: () => api.listReminders(),
    refetchInterval: 120000,
  });
  const reminderCount = reminders.length;

  // Notify when new email-detected suggestions appear.
  const prevCount = useRef<number | null>(null);
  useEffect(() => {
    if (prevCount.current !== null && pendingCount > prevCount.current) {
      const delta = pendingCount - prevCount.current;
      if (
        typeof Notification !== "undefined" &&
        Notification.permission === "granted"
      ) {
        new Notification("Job Application Tracker", {
          body: `${delta} new job email${delta === 1 ? "" : "s"} to review.`,
        });
      }
    }
    prevCount.current = pendingCount;
  }, [pendingCount]);

  // Weekly digest as a desktop notification, at most once every 7 days.
  const { data: digest } = useQuery({
    queryKey: ["digest"],
    queryFn: () => api.getDigest(),
    refetchInterval: 3600000,
  });
  useEffect(() => {
    if (
      !digest ||
      typeof Notification === "undefined" ||
      Notification.permission !== "granted"
    ) {
      return;
    }
    const now = Date.now();
    const last = localStorage.getItem(DIGEST_NOTIFIED_KEY);
    if (last && !shouldNotifyDigest(last, now)) return;
    if (last) {
      new Notification("Your week in job applications", {
        body: digestSummary(digest),
      });
    }
    localStorage.setItem(DIGEST_NOTIFIED_KEY, new Date(now).toISOString());
  }, [digest]);

  return (
    <aside className="sidebar">
      <div className="brand">
        <BrandMark />
        AppTracker
      </div>

      <NavLink to="/" end className="nav-link">
        Dashboard
      </NavLink>
      <NavLink to="/add" className="nav-link">
        Add Application
      </NavLink>
      <NavLink to="/analytics" className="nav-link">
        Analytics
      </NavLink>
      <NavLink to="/review" className="nav-link">
        Review Queue
        {pendingCount > 0 && <span className="nav-badge">{pendingCount}</span>}
      </NavLink>
      <NavLink to="/follow-ups" className="nav-link">
        Follow-ups
        {reminderCount > 0 && <span className="nav-badge">{reminderCount}</span>}
      </NavLink>
      <NavLink to="/contacts" className="nav-link">
        Contacts
      </NavLink>
      <NavLink to="/offers" className="nav-link">
        Offers
      </NavLink>
      <NavLink to="/settings" className="nav-link">
        Settings
      </NavLink>

      <div className="spacer" />
      <div className="muted" style={{ fontSize: 11, padding: "0 12px" }}>
        Ctrl/⌘ K for commands
      </div>
    </aside>
  );
}

export default function App() {
  return (
    <div className="app-shell">
      <Sidebar />
      <CommandPalette />
      <main className="content">
        <SyncToast />
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/add" element={<AddApplication />} />
          <Route path="/analytics" element={<Analytics />} />
          <Route path="/applications/:id" element={<ApplicationDetail />} />
          <Route path="/applications/:id/edit" element={<EditApplication />} />
          <Route path="/review" element={<ReviewQueue />} />
          <Route path="/follow-ups" element={<FollowUps />} />
          <Route path="/contacts" element={<Contacts />} />
          <Route path="/contacts/:id" element={<ContactDetail />} />
          <Route path="/offers" element={<Offers />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </main>
    </div>
  );
}
