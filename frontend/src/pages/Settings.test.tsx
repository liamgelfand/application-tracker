import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EmailAccount } from "../api/types";
import { api } from "../api/client";
import Settings from "./Settings";

vi.mock("../api/client", () => ({
  api: {
    listProviders: vi.fn(),
    listEmailAccounts: vi.fn(),
    getSettings: vi.fn(),
    getSyncProgress: vi.fn(),
    getUpdateStatus: vi.fn(),
    createEmailAccount: vi.fn(),
    startEmailOAuth: vi.fn(),
    updateEmailAccount: vi.fn(),
    testSavedEmailAccount: vi.fn(),
    backupUrl: () => "/api/backup",
  },
}));

const mocked = vi.mocked(api);

function account(overrides: Partial<EmailAccount> = {}): EmailAccount {
  return {
    id: 7,
    name: "Work",
    imap_host: "outlook.office365.com",
    imap_port: 993,
    username: "me@contoso.com",
    use_ssl: true,
    folder: "INBOX",
    active: true,
    auth_type: "oauth_microsoft",
    instant_sync: false,
    has_password: false,
    has_oauth_client_secret: false,
    has_oauth_token: false,
    last_synced_at: null,
    created_at: "2026-12-01T00:00:00",
    ...overrides,
  };
}

function renderSettings() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Settings />
    </QueryClientProvider>
  );
}

describe("Settings email accounts", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocked.listProviders.mockResolvedValue([]);
    mocked.listEmailAccounts.mockResolvedValue([]);
    // Not under test: leave these loading.
    const pending = () => new Promise<never>(() => {});
    mocked.getSettings.mockImplementation(pending);
    mocked.getSyncProgress.mockImplementation(pending);
    mocked.getUpdateStatus.mockImplementation(pending);
  });

  it("adds a Google OAuth inbox and opens the consent page", async () => {
    const user = userEvent.setup();
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    mocked.createEmailAccount.mockResolvedValue(account({ auth_type: "oauth_google" }));
    mocked.startEmailOAuth.mockResolvedValue({ auth_url: "https://accounts.google.com/x" });
    renderSettings();

    await user.click(await screen.findByText("+ Add Inbox"));
    await user.selectOptions(screen.getByLabelText("Sign-in method"), "oauth_google");
    expect(screen.getByPlaceholderText("imap.gmail.com")).toHaveValue("imap.gmail.com");
    expect(screen.queryByText("Password / app password", { selector: "label" })).toBeNull();
    expect(screen.queryByText("Test Connection")).toBeNull();

    await user.type(screen.getByLabelText("OAuth client ID"), "cid");
    await user.type(screen.getByLabelText(/Client secret/), "shh");
    await user.click(screen.getByText("Save & Sign in with Google"));

    await waitFor(() => expect(mocked.startEmailOAuth).toHaveBeenCalledWith(7));
    const payload = mocked.createEmailAccount.mock.calls[0][0];
    expect(payload).toMatchObject({
      auth_type: "oauth_google",
      oauth_client_id: "cid",
      oauth_client_secret: "shh",
    });
    expect(payload).not.toHaveProperty("password");
    expect(open).toHaveBeenCalledWith("https://accounts.google.com/x", "_blank", "noopener");
  });

  it("shows sign-in status and toggles instant sync", async () => {
    const user = userEvent.setup();
    mocked.listEmailAccounts.mockResolvedValue([account()]);
    mocked.updateEmailAccount.mockResolvedValue(account({ instant_sync: true }));
    renderSettings();

    expect(await screen.findByText(/Microsoft sign-in: not signed in/)).toBeInTheDocument();
    expect(screen.getByText("Sign in with Microsoft")).toBeInTheDocument();

    await user.click(screen.getByLabelText("Instant sync"));
    await waitFor(() =>
      expect(mocked.updateEmailAccount).toHaveBeenCalledWith(7, { instant_sync: true })
    );
  });
});
