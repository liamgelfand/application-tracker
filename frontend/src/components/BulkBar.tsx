import { useState } from "react";
import type { ApplicationStatus, BulkEditPayload, TagWithCount } from "../api/types";
import { STATUSES, STATUS_LABELS } from "../lib/statuses";

interface BulkBarProps {
  ids: number[];
  tags: TagWithCount[];
  busy: boolean;
  onRun: (payload: BulkEditPayload) => void;
  onClear: () => void;
}

export default function BulkBar({ ids, tags, busy, onRun, onClear }: BulkBarProps) {
  const [tagId, setTagId] = useState("");
  const count = ids.length;

  const runTag = (action: "add_tags" | "remove_tags") => {
    if (tagId) onRun({ ids, action, tag_ids: [Number(tagId)] });
  };
  const onDelete = () => {
    if (window.confirm(`Delete ${count} application${count === 1 ? "" : "s"}? This cannot be undone.`)) {
      onRun({ ids, action: "delete" });
    }
  };

  return (
    <div className="bulk-bar" role="toolbar" aria-label="Bulk actions">
      <strong>{count} selected</strong>
      <select
        aria-label="Set status"
        value=""
        disabled={busy || count === 0}
        onChange={(e) => {
          if (e.target.value)
            onRun({ ids, action: "set_status", status: e.target.value as ApplicationStatus });
        }}
        style={{ width: "auto" }}
      >
        <option value="">Set status…</option>
        {STATUSES.map((s) => (
          <option key={s} value={s}>
            {STATUS_LABELS[s]}
          </option>
        ))}
      </select>
      <select
        aria-label="Tag"
        value={tagId}
        onChange={(e) => setTagId(e.target.value)}
        style={{ width: "auto" }}
      >
        <option value="">Tag…</option>
        {tags.map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
      </select>
      <button
        className="btn-secondary"
        disabled={busy || count === 0 || !tagId}
        onClick={() => runTag("add_tags")}
      >
        Add tag
      </button>
      <button
        className="btn-secondary"
        disabled={busy || count === 0 || !tagId}
        onClick={() => runTag("remove_tags")}
      >
        Remove tag
      </button>
      <button className="btn-danger" disabled={busy || count === 0} onClick={onDelete}>
        Delete
      </button>
      <div className="spacer" />
      <button className="btn-ghost" onClick={onClear}>
        Cancel
      </button>
    </div>
  );
}
