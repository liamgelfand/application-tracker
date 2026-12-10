export interface PaletteItem {
  id: string;
  group: "Pages" | "Actions" | "Applications";
  label: string;
  hint?: string;
  /** Extra words that should match the query but are not shown. */
  keywords?: string;
  run: () => void;
}

/** Every whitespace-separated query term must appear in the label or keywords. */
export function matchesQuery(item: PaletteItem, query: string): boolean {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (terms.length === 0) return true;
  const hay = `${item.label} ${item.keywords ?? ""}`.toLowerCase();
  return terms.every((t) => hay.includes(t));
}

export function filterItems(items: PaletteItem[], query: string): PaletteItem[] {
  return items.filter((i) => matchesQuery(i, query));
}

/** Ctrl+K on Windows/Linux, Cmd+K on macOS. */
export function isPaletteShortcut(e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey">): boolean {
  return (e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k";
}

/** Wrap an index into [0, length); returns -1 when there is nothing to select. */
export function moveIndex(current: number, delta: number, length: number): number {
  if (length === 0) return -1;
  return (((current + delta) % length) + length) % length;
}
