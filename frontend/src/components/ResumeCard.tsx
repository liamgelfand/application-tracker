import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AppSettings } from "../api/types";

export const MAX_RESUME_CHARS = 30000;

/** Settings card holding the base resume that tailoring suggestions start from. */
export default function ResumeCard({ settings }: { settings: AppSettings | undefined }) {
  const queryClient = useQueryClient();
  const saved = settings?.resume_text ?? "";
  const [text, setText] = useState(saved);
  // Follow the server value when it loads or changes underneath us.
  useEffect(() => setText(saved), [saved]);

  const save = useMutation({
    mutationFn: (value: string) => api.updateSettings({ resume_text: value }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["settings"] }),
  });

  const dirty = text.trim() !== saved;
  const tooLong = text.length > MAX_RESUME_CHARS;

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <strong>Base resume</strong>
      <p className="muted" style={{ margin: "4px 0 10px", fontSize: 13 }}>
        Paste your resume as plain text. It is stored only on this computer and is
        sent to your AI provider only when you ask for tailoring suggestions on an
        application.
      </p>
      <textarea
        aria-label="Base resume"
        rows={10}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="flex-between" style={{ marginTop: 8 }}>
        <span className={tooLong ? "" : "muted"} style={{ fontSize: 12 }}>
          {text.length.toLocaleString()} / {MAX_RESUME_CHARS.toLocaleString()} characters
        </span>
        <button
          className="btn-primary"
          disabled={!dirty || tooLong || save.isPending}
          onClick={() => save.mutate(text)}
        >
          Save resume
        </button>
      </div>
      {save.error && (
        <div className="alert alert-error" style={{ marginTop: 10 }}>
          {(save.error as Error).message}
        </div>
      )}
    </div>
  );
}
