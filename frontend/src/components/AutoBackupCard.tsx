import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AutoBackupUpdate } from "../api/types";

const INTERVAL_OPTIONS = [
  { hours: 1, label: "Every hour" },
  { hours: 6, label: "Every 6 hours" },
  { hours: 24, label: "Daily" },
  { hours: 168, label: "Weekly" },
];

function formatSize(bytes: number): string {
  return bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export default function AutoBackupCard() {
  const queryClient = useQueryClient();
  const { data } = useQuery({
    queryKey: ["auto-backup"],
    queryFn: api.autoBackupStatus,
    refetchInterval: 60_000,
  });
  const [folder, setFolder] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (data) setFolder(data.folder);
  }, [data?.folder]); // eslint-disable-line react-hooks/exhaustive-deps

  const onOk = (text?: string) => {
    setError(null);
    setMessage(text ?? null);
    queryClient.invalidateQueries({ queryKey: ["auto-backup"] });
  };
  const onFail = (e: Error) => {
    setMessage(null);
    setError(e.message);
    queryClient.invalidateQueries({ queryKey: ["auto-backup"] });
  };

  const save = useMutation({
    mutationFn: (data: AutoBackupUpdate) => api.updateAutoBackup(data),
    onSuccess: () => onOk("Saved."),
    onError: onFail,
  });
  const run = useMutation({
    mutationFn: () => api.runAutoBackup(),
    onSuccess: () => onOk("Backup written."),
    onError: onFail,
  });
  const restore = useMutation({
    mutationFn: (name: string) => api.restoreAutoBackup(name),
    onSuccess: (r) => {
      onOk(r.message);
      queryClient.invalidateQueries();
    },
    onError: onFail,
  });

  const busy = save.isPending || run.isPending || restore.isPending;
  const intervals =
    data && !INTERVAL_OPTIONS.some((o) => o.hours === data.interval_hours)
      ? [
          ...INTERVAL_OPTIONS,
          { hours: data.interval_hours, label: `Every ${data.interval_hours} hours` },
        ]
      : INTERVAL_OPTIONS;

  return (
    <div className="card" style={{ marginBottom: 20 }}>
      <strong>Automatic backups</strong>
      <p className="muted" style={{ margin: "4px 0 12px", fontSize: 13 }}>
        Saves a snapshot of your data to a folder on a schedule and keeps the
        newest few. Each file includes the encryption key, so keep the folder
        private.
      </p>

      <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <input
          type="checkbox"
          checked={data?.enabled ?? false}
          disabled={!data || busy}
          onChange={(e) => save.mutate({ enabled: e.target.checked })}
        />
        Back up automatically
      </label>

      <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
        <input
          aria-label="Backup folder"
          placeholder="C:\Users\you\Documents\AppTracker backups"
          value={folder}
          onChange={(e) => setFolder(e.target.value)}
          style={{ flex: 1, minWidth: 240 }}
        />
        <button
          className="btn-secondary"
          disabled={busy || folder.trim() === (data?.folder ?? "")}
          onClick={() => save.mutate({ folder })}
        >
          Save folder
        </button>
      </div>

      <div style={{ display: "flex", gap: 16, marginTop: 10, flexWrap: "wrap" }}>
        <label>
          Frequency{" "}
          <select
            aria-label="Backup frequency"
            value={data?.interval_hours ?? 24}
            disabled={!data || busy}
            onChange={(e) => save.mutate({ interval_hours: Number(e.target.value) })}
          >
            {intervals.map((o) => (
              <option key={o.hours} value={o.hours}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Keep last{" "}
          <input
            type="number"
            aria-label="Backups to keep"
            min={1}
            max={100}
            style={{ width: 70 }}
            defaultValue={data?.keep ?? 7}
            key={data?.keep}
            disabled={!data || busy}
            onBlur={(e) => {
              const keep = Number(e.target.value);
              if (data && keep !== data.keep) save.mutate({ keep });
            }}
          />
        </label>
        <button
          className="btn-primary"
          disabled={!data?.folder || busy}
          onClick={() => run.mutate()}
        >
          {run.isPending ? "Backing up..." : "Back up now"}
        </button>
      </div>

      <p className="muted" style={{ fontSize: 13, margin: "10px 0 0" }}>
        {data?.last_backup_at
          ? `Last backup: ${new Date(data.last_backup_at).toLocaleString()}`
          : "No backup has run yet."}
      </p>
      {data?.last_error && (
        <div className="alert alert-error">Last backup failed: {data.last_error}</div>
      )}

      {data && data.backups.length > 0 && (
        <ul style={{ listStyle: "none", padding: 0, margin: "10px 0 0" }}>
          {data.backups.map((b) => (
            <li key={b.name} className="flex-between" style={{ padding: "4px 0" }}>
              <span style={{ fontSize: 13 }}>
                {new Date(b.created_at).toLocaleString()} · {formatSize(b.size_bytes)}
              </span>
              <button
                className="btn-secondary"
                disabled={busy}
                aria-label={`Restore ${b.name}`}
                onClick={() => {
                  if (
                    confirm(
                      "Restoring replaces everything currently in AppTracker with " +
                        "this backup. Your current data is first moved to a " +
                        "pre-restore folder in the app data directory. Continue?"
                    )
                  )
                    restore.mutate(b.name);
                }}
              >
                Restore
              </button>
            </li>
          ))}
        </ul>
      )}

      {message && <div className="alert alert-success">{message}</div>}
      {error && <div className="alert alert-error">{error}</div>}
    </div>
  );
}
