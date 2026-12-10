import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Application } from "../api/types";
import { STATUS_LABELS } from "../lib/statuses";
import {
  filterItems,
  isPaletteShortcut,
  moveIndex,
  type PaletteItem,
} from "../lib/palette";

const PAGES: { path: string; label: string; keywords?: string }[] = [
  { path: "/", label: "Dashboard", keywords: "home board table" },
  { path: "/add", label: "Add Application", keywords: "new create" },
  { path: "/analytics", label: "Analytics", keywords: "stats charts" },
  { path: "/review", label: "Review Queue", keywords: "suggestions inbox" },
  { path: "/follow-ups", label: "Follow-ups", keywords: "reminders" },
  { path: "/settings", label: "Settings", keywords: "preferences email llm" },
];

// Stable reference: a fresh [] default would re-trigger effects every render.
const NO_MATCHES: Application[] = [];

/** Ctrl/Cmd+K launcher: pages, actions, and application search. */
export default function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isPaletteShortcut(e)) {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (open) {
      returnFocus.current = document.activeElement as HTMLElement | null;
      inputRef.current?.focus();
    } else {
      setQuery("");
      returnFocus.current?.focus?.();
    }
  }, [open]);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 200);
    return () => clearTimeout(t);
  }, [query]);

  const { data: matches = NO_MATCHES } = useQuery({
    queryKey: ["applications", "palette", debounced],
    queryFn: () => api.listApplications({ search: debounced }),
    enabled: open && debounced.length >= 2,
  });

  const items = useMemo<PaletteItem[]>(() => {
    const go = (path: string) => () => navigate(path);
    const pages: PaletteItem[] = PAGES.map((p) => ({
      id: `page:${p.path}`,
      group: "Pages",
      label: `Go to ${p.label}`,
      keywords: p.keywords,
      run: go(p.path),
    }));
    const actions: PaletteItem[] = [
      {
        id: "action:sync",
        group: "Actions",
        label: "Sync inbox now",
        keywords: "email refresh",
        run: async () => {
          const accounts = await api.listEmailAccounts();
          for (const a of accounts.filter((x) => x.active)) {
            await api.syncEmailAccount(a.id);
          }
          queryClient.invalidateQueries({ queryKey: ["suggestions"] });
          queryClient.invalidateQueries({ queryKey: ["applications"] });
        },
      },
      {
        id: "action:export-csv",
        group: "Actions",
        label: "Export applications as CSV",
        keywords: "download",
        run: () => window.location.assign(api.exportUrl("csv")),
      },
      {
        id: "action:export-json",
        group: "Actions",
        label: "Export applications as JSON",
        keywords: "download",
        run: () => window.location.assign(api.exportUrl("json")),
      },
    ];
    const apps: PaletteItem[] = matches.slice(0, 8).map((a) => ({
      id: `app:${a.id}`,
      group: "Applications",
      label: `${a.company} — ${a.title}`,
      hint: STATUS_LABELS[a.status],
      run: go(`/applications/${a.id}`),
    }));
    // Applications are already matched server-side, so skip the text filter.
    return [...filterItems([...pages, ...actions], query), ...apps];
  }, [matches, query, navigate, queryClient]);

  useEffect(() => setActive(0), [query, matches]);

  if (!open) return null;

  const close = () => setOpen(false);
  const choose = (item: PaletteItem | undefined) => {
    if (!item) return;
    close();
    void item.run();
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => moveIndex(i, 1, items.length));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => moveIndex(i, -1, items.length));
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(items[active]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      close();
    } else if (e.key === "Tab") {
      e.preventDefault(); // keep focus on the input while the dialog is open
    }
  };

  let lastGroup = "";
  return (
    <div className="palette-overlay" onMouseDown={close}>
      <div
        className="palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={onKeyDown}
      >
        <input
          ref={inputRef}
          role="combobox"
          aria-expanded="true"
          aria-controls="palette-list"
          aria-activedescendant={items[active] ? `palette-item-${active}` : undefined}
          aria-label="Search commands and applications"
          placeholder="Type a command or search applications…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <ul id="palette-list" className="palette-list" role="listbox">
          {items.length === 0 && <li className="palette-group">No results</li>}
          {items.map((item, i) => {
            const header = item.group !== lastGroup;
            lastGroup = item.group;
            return (
              <li key={item.id} role="presentation">
                {header && <div className="palette-group">{item.group}</div>}
                <div
                  id={`palette-item-${i}`}
                  role="option"
                  aria-selected={i === active}
                  className="palette-item"
                  onMouseEnter={() => setActive(i)}
                  onClick={() => choose(item)}
                >
                  <span>{item.label}</span>
                  {item.hint && <span className="muted">{item.hint}</span>}
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
