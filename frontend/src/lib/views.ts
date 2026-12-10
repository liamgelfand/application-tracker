import type { Application, SavedViewConfig } from "../api/types";
import { STATUSES } from "./statuses";

export const DEFAULT_VIEW_CONFIG: SavedViewConfig = {
  status: null,
  search: "",
  tag_ids: [],
  sort: "updated",
  direction: "desc",
};

export const SORT_LABELS: Record<SavedViewConfig["sort"], string> = {
  updated: "Last updated",
  created: "Date added",
  company: "Company",
  title: "Title",
  status: "Status",
  date_applied: "Date applied",
};

export function sameConfig(a: SavedViewConfig, b: SavedViewConfig): boolean {
  const ids = (c: SavedViewConfig) => [...c.tag_ids].sort((x, y) => x - y).join(",");
  return (
    a.status === b.status &&
    a.search === b.search &&
    a.sort === b.sort &&
    a.direction === b.direction &&
    ids(a) === ids(b)
  );
}

function sortKey(app: Application, sort: SavedViewConfig["sort"]): string | number {
  switch (sort) {
    case "company":
      return app.company.toLowerCase();
    case "title":
      return app.title.toLowerCase();
    case "status":
      return STATUSES.indexOf(app.status);
    case "created":
      return app.created_at;
    case "date_applied":
      return app.date_applied ?? "";
    default:
      return app.updated_at;
  }
}

/** Stable client-side sort; applications without a date_applied sort last. */
export function sortApplications(
  apps: Application[],
  sort: SavedViewConfig["sort"],
  direction: SavedViewConfig["direction"]
): Application[] {
  const sign = direction === "asc" ? 1 : -1;
  return apps
    .map((app, i) => ({ app, i }))
    .sort((x, y) => {
      if (sort === "date_applied") {
        const xe = !x.app.date_applied;
        const ye = !y.app.date_applied;
        if (xe !== ye) return xe ? 1 : -1;
      }
      const a = sortKey(x.app, sort);
      const b = sortKey(y.app, sort);
      if (a < b) return -sign;
      if (a > b) return sign;
      return x.i - y.i;
    })
    .map((x) => x.app);
}
