import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { SavedView, SavedViewConfig } from "../api/types";
import { DEFAULT_VIEW_CONFIG, sameConfig } from "../lib/views";

interface ViewsBarProps {
  config: SavedViewConfig;
  onApply: (config: SavedViewConfig) => void;
}

/** Quick-switch strip of saved filter/sort/search combinations. */
export default function ViewsBar({ config, onApply }: ViewsBarProps) {
  const queryClient = useQueryClient();
  const { data: views = [] } = useQuery({
    queryKey: ["views"],
    queryFn: () => api.listViews(),
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["views"] });
  const create = useMutation({
    mutationFn: (name: string) => api.createView(name, config),
    onSuccess: refresh,
  });
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      api.updateView(id, { name }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.deleteView(id),
    onSuccess: refresh,
  });

  const active = views.find((v) => sameConfig(v.config, config));
  const isDefault = sameConfig(config, DEFAULT_VIEW_CONFIG);
  const error = (create.error ?? rename.error ?? remove.error) as Error | null;

  const onSave = () => {
    const name = window.prompt("Name this view")?.trim();
    if (name) create.mutate(name);
  };
  const onRename = (v: SavedView) => {
    const name = window.prompt("Rename view", v.name)?.trim();
    if (name && name !== v.name) rename.mutate({ id: v.id, name });
  };
  const onDelete = (v: SavedView) => {
    if (window.confirm(`Delete the view "${v.name}"?`)) remove.mutate(v.id);
  };

  if (views.length === 0 && isDefault) return null;

  return (
    <div className="views-bar" role="group" aria-label="Saved views">
      <button
        className={`btn-secondary view-pill ${isDefault ? "active" : ""}`}
        onClick={() => onApply(DEFAULT_VIEW_CONFIG)}
      >
        All
      </button>
      {views.map((v) => (
        <span key={v.id} style={{ display: "inline-flex", gap: 2 }}>
          <button
            className={`btn-secondary view-pill ${active?.id === v.id ? "active" : ""}`}
            aria-pressed={active?.id === v.id}
            onClick={() => onApply(v.config)}
          >
            {v.name}
          </button>
          <button
            className="btn-ghost"
            aria-label={`Rename view ${v.name}`}
            title="Rename"
            onClick={() => onRename(v)}
          >
            ✎
          </button>
          <button
            className="btn-ghost"
            aria-label={`Delete view ${v.name}`}
            title="Delete"
            onClick={() => onDelete(v)}
          >
            ✕
          </button>
        </span>
      ))}
      {!active && !isDefault && (
        <button className="btn-secondary" onClick={onSave} disabled={create.isPending}>
          Save current view
        </button>
      )}
      {error && <span className="muted">{error.message}</span>}
    </div>
  );
}
