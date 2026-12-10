import { describe, expect, it } from "vitest";
import { filterItems, isPaletteShortcut, moveIndex, type PaletteItem } from "./palette";

const item = (label: string, keywords?: string): PaletteItem => ({
  id: label,
  group: "Pages",
  label,
  keywords,
  run: () => {},
});

describe("filterItems", () => {
  const items = [item("Go to Dashboard", "home board"), item("Go to Settings"), item("Export CSV")];

  it("returns everything for an empty query", () => {
    expect(filterItems(items, "  ")).toHaveLength(3);
  });

  it("requires all terms, case-insensitively, across label and keywords", () => {
    expect(filterItems(items, "GO dash").map((i) => i.label)).toEqual(["Go to Dashboard"]);
    expect(filterItems(items, "home").map((i) => i.label)).toEqual(["Go to Dashboard"]);
    expect(filterItems(items, "go csv")).toEqual([]);
  });
});

describe("isPaletteShortcut", () => {
  it("accepts Ctrl+K and Cmd+K only", () => {
    expect(isPaletteShortcut({ key: "k", ctrlKey: true, metaKey: false, altKey: false })).toBe(true);
    expect(isPaletteShortcut({ key: "K", ctrlKey: false, metaKey: true, altKey: false })).toBe(true);
    expect(isPaletteShortcut({ key: "k", ctrlKey: false, metaKey: false, altKey: false })).toBe(false);
    expect(isPaletteShortcut({ key: "j", ctrlKey: true, metaKey: false, altKey: false })).toBe(false);
  });
});

describe("moveIndex", () => {
  it("wraps in both directions and handles empty lists", () => {
    expect(moveIndex(0, -1, 3)).toBe(2);
    expect(moveIndex(2, 1, 3)).toBe(0);
    expect(moveIndex(0, 1, 0)).toBe(-1);
  });
});
