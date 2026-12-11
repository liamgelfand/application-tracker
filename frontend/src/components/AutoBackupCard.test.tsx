import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AutoBackupStatus } from "../api/types";
import { api } from "../api/client";
import AutoBackupCard from "./AutoBackupCard";

vi.mock("../api/client", () => ({
  api: {
    autoBackupStatus: vi.fn(),
    updateAutoBackup: vi.fn(),
    runAutoBackup: vi.fn(),
    restoreAutoBackup: vi.fn(),
  },
}));

const NAME = "apptracker-auto-20261210-100000.zip";
const STATUS: AutoBackupStatus = {
  enabled: true,
  folder: "C:\\backups",
  interval_hours: 24,
  keep: 7,
  last_backup_at: "2026-12-10T10:00:00+00:00",
  last_error: null,
  backups: [{ name: NAME, size_bytes: 20480, created_at: "2026-12-10T10:00:00+00:00" }],
};

function renderCard() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AutoBackupCard />
    </QueryClientProvider>
  );
}

describe("AutoBackupCard", { timeout: 20_000 }, () => {
  beforeEach(() => {
    vi.mocked(api.autoBackupStatus).mockReset().mockResolvedValue(STATUS);
    vi.mocked(api.updateAutoBackup).mockReset().mockResolvedValue(STATUS);
    vi.mocked(api.runAutoBackup).mockReset().mockResolvedValue(STATUS);
    vi.mocked(api.restoreAutoBackup).mockReset().mockResolvedValue({ message: "Restored." });
  });

  it("shows status, folder and the backup list", async () => {
    renderCard();
    await screen.findByLabelText(`Restore ${NAME}`);
    expect(screen.getByLabelText("Backup folder")).toHaveValue("C:\\backups");
    expect(screen.getByText(/Last backup:/)).toBeInTheDocument();
    expect(screen.getByLabelText(`Restore ${NAME}`)).toBeInTheDocument();
  });

  it("surfaces the last error", async () => {
    vi.mocked(api.autoBackupStatus).mockResolvedValue({ ...STATUS, last_error: "disk full" });
    renderCard();
    expect(await screen.findByText(/disk full/)).toBeInTheDocument();
  });

  it("toggles enabled and runs a backup now", async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(await screen.findByLabelText("Back up automatically"));
    await waitFor(() => expect(api.updateAutoBackup).toHaveBeenCalledWith({ enabled: false }));
    await user.click(screen.getByText("Back up now"));
    await waitFor(() => expect(api.runAutoBackup).toHaveBeenCalled());
  });

  it("restores only after confirmation", async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValueOnce(false);
    renderCard();
    const button = await screen.findByLabelText(`Restore ${NAME}`);
    await user.click(button);
    expect(api.restoreAutoBackup).not.toHaveBeenCalled();

    confirmSpy.mockReturnValueOnce(true);
    await user.click(button);
    await waitFor(() => expect(api.restoreAutoBackup).toHaveBeenCalledWith(NAME));
    confirmSpy.mockRestore();
  });
});
