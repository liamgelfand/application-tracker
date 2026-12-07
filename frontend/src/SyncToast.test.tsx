import { render, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { SyncToast } from "./App";
import { api } from "./api/client";
import type { SyncProgress } from "./api/types";

function progress(finished: number): SyncProgress {
  return {
    running: false,
    account_id: null,
    account_name: null,
    phase: finished ? "done" : "idle",
    current: 0,
    total: 0,
    message: "",
    stalled: false,
    idle_seconds: 0,
    finished,
  };
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(
    <QueryClientProvider client={client}>
      <SyncToast />
    </QueryClientProvider>
  );
  const refreshedKeys = () =>
    invalidate.mock.calls
      .map(([filters]) => filters?.queryKey?.[0])
      .filter((key) => key !== "syncProgress");
  return { client, refreshedKeys };
}

describe("SyncToast", () => {
  it("refreshes data when a sync finished between two polls", async () => {
    // `running` is never observed as true: the sync started and ended
    // between polls, which is the case the old running-edge check missed.
    const get = vi
      .spyOn(api, "getSyncProgress")
      .mockResolvedValueOnce(progress(3))
      .mockResolvedValue(progress(4));
    const { client, refreshedKeys } = setup();

    await waitFor(() =>
      expect(client.getQueryData<SyncProgress>(["syncProgress"])?.finished).toBe(3)
    );
    expect(refreshedKeys()).toEqual([]);

    await client.invalidateQueries({ queryKey: ["syncProgress"] });

    await waitFor(() =>
      expect(refreshedKeys()).toEqual(["emailAccounts", "suggestions", "applications"])
    );
    get.mockRestore();
  });

  it("does not refresh on first load or when nothing finished", async () => {
    const get = vi.spyOn(api, "getSyncProgress").mockResolvedValue(progress(7));
    const { client, refreshedKeys } = setup();

    await waitFor(() =>
      expect(client.getQueryData<SyncProgress>(["syncProgress"])?.finished).toBe(7)
    );
    await client.invalidateQueries({ queryKey: ["syncProgress"] });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));

    expect(refreshedKeys()).toEqual([]);
    get.mockRestore();
  });
});
