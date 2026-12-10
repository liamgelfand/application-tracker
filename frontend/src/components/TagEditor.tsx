import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Tag } from "../api/types";
import { TagChip } from "./TagChip";

/** Edit the tags on one application: remove chips, attach existing, or create. */
export default function TagEditor({ appId, tags }: { appId: number; tags: Tag[] }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState("");
  const { data: allTags = [] } = useQuery({
    queryKey: ["tags"],
    queryFn: () => api.listTags(),
  });

  const save = useMutation({
    mutationFn: async (next: { ids: number[]; create?: string }) => {
      const ids = [...next.ids];
      if (next.create) ids.push((await api.createTag(next.create)).id);
      return api.setApplicationTags(appId, ids);
    },
    onSuccess: () => {
      setDraft("");
      queryClient.invalidateQueries({ queryKey: ["application", appId] });
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["tags"] });
    },
  });

  const currentIds = tags.map((t) => t.id);
  const available = allTags.filter((t) => !currentIds.includes(t.id));

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const name = draft.trim();
    if (!name) return;
    const existing = allTags.find((t) => t.name.toLowerCase() === name.toLowerCase());
    if (existing) {
      if (!currentIds.includes(existing.id))
        save.mutate({ ids: [...currentIds, existing.id] });
      else setDraft("");
    } else {
      save.mutate({ ids: currentIds, create: name });
    }
  };

  return (
    <div className="card">
      <strong>Tags</strong>
      <div className="tag-row" style={{ marginBottom: 10 }}>
        {tags.length === 0 && <span className="muted">No tags yet</span>}
        {tags.map((t) => (
          <TagChip
            key={t.id}
            tag={t}
            onRemove={() => save.mutate({ ids: currentIds.filter((id) => id !== t.id) })}
          />
        ))}
      </div>
      <form onSubmit={submit} style={{ display: "flex", gap: 6 }}>
        <input
          list={`tag-options-${appId}`}
          aria-label="Add tag"
          placeholder="Add or create a tag…"
          maxLength={50}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <datalist id={`tag-options-${appId}`}>
          {available.map((t) => (
            <option key={t.id} value={t.name} />
          ))}
        </datalist>
        <button className="btn-secondary" type="submit" disabled={save.isPending || !draft.trim()}>
          Add
        </button>
      </form>
      {save.isError && (
        <div className="alert alert-error" style={{ marginTop: 8 }}>
          {(save.error as Error).message}
        </div>
      )}
    </div>
  );
}
