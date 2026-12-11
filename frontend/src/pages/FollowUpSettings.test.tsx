import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AppSettings } from "../api/types";
import { api } from "../api/client";
import { FollowUpSettings } from "./Settings";

vi.mock("../api/client", () => ({
  api: { updateSettings: vi.fn() },
}));

const SETTINGS: AppSettings = {
  email_poll_interval_seconds: 900,
  auto_apply_suggestions: false,
  min_suggestion_confidence: 70,
  follow_up_days: 14,
  hidden_board_statuses: [],
  follow_up_days_by_status: { interview: 5 },
  auto_ghost_enabled: false,
  auto_ghost_days: 45,
  resume_text: "",
};

function renderSettings(settings: AppSettings = SETTINGS) {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <FollowUpSettings settings={settings} />
    </QueryClientProvider>
  );
}

describe("FollowUpSettings", () => {
  beforeEach(() => {
    vi.mocked(api.updateSettings).mockReset().mockResolvedValue(SETTINGS);
  });

  it("shows overrides and the fallback for stages without one", () => {
    renderSettings();
    expect(screen.getByLabelText("Interview")).toHaveValue("5");
    expect(screen.getByLabelText("Applied")).toHaveValue("");
    expect(screen.getAllByText("Default (14 days)")).toHaveLength(4);
  });

  it("saves a stage window and clears it back to default", async () => {
    const user = userEvent.setup();
    renderSettings();

    await user.selectOptions(screen.getByLabelText("Applied"), "10");
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith({
        follow_up_days_by_status: { applied: 10 },
      })
    );

    await user.selectOptions(screen.getByLabelText("Interview"), "");
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenLastCalledWith({
        follow_up_days_by_status: { interview: null },
      })
    );
  });

  it("toggles auto-ghosting and keeps a custom saved window selectable", async () => {
    const user = userEvent.setup();
    renderSettings({ ...SETTINGS, auto_ghost_days: 50 });

    expect(screen.getByLabelText("Days of silence before ghosting")).toHaveValue("50");
    await user.click(screen.getByLabelText("Auto-mark as Ghosted"));
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith({ auto_ghost_enabled: true })
    );
  });
});
