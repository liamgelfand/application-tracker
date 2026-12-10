import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { FollowUpDraft } from "../api/types";
import FollowUpDraftModal from "./FollowUpDraftModal";

const draft: FollowUpDraft = {
  to: "jane@acme.com",
  subject: "Following up: SWE",
  body: "Hi Jane,\n\nAny news?",
  source: "template",
  note: "No AI provider is configured, so a template was used.",
};

function renderModal(contactId: number | null = 3) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <FollowUpDraftModal applicationId={7} contactId={contactId} onClose={() => {}} />
    </QueryClientProvider>
  );
}

afterEach(() => vi.restoreAllMocks());

describe("FollowUpDraftModal", () => {
  it("generates a draft for the application and contact and shows it", async () => {
    const gen = vi.spyOn(api, "generateFollowUpDraft").mockResolvedValue(draft);
    renderModal();

    expect(await screen.findByLabelText("Subject")).toHaveValue("Following up: SWE");
    expect(screen.getByLabelText("To")).toHaveValue("jane@acme.com");
    expect(screen.getByLabelText("Body")).toHaveValue("Hi Jane,\n\nAny news?");
    expect(screen.getByText(/template was used/)).toBeInTheDocument();
    expect(gen).toHaveBeenCalledWith(7, 3);
  });

  it("builds the mailto link from the edited text", async () => {
    vi.spyOn(api, "generateFollowUpDraft").mockResolvedValue(draft);
    renderModal();

    const subject = await screen.findByLabelText("Subject");
    await userEvent.clear(subject);
    await userEvent.type(subject, "Hello & hi");

    const link = screen.getByRole("link", { name: "Open in mail app" });
    expect(link.getAttribute("href")).toContain(
      "mailto:jane@acme.com?subject=Hello%20%26%20hi&body="
    );
  });

  it("copies the subject and body to the clipboard", async () => {
    vi.spyOn(api, "generateFollowUpDraft").mockResolvedValue(draft);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    renderModal();

    await userEvent.click(await screen.findByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("Subject: Following up: SWE\n\nHi Jane,\n\nAny news?");
    expect(await screen.findByRole("button", { name: "Copied!" })).toBeInTheDocument();
  });

  it("shows an error when generation fails", async () => {
    vi.spyOn(api, "generateFollowUpDraft").mockRejectedValue(new Error("Application not found"));
    renderModal(null);
    expect(await screen.findByText("Application not found")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open in mail app" })).not.toBeInTheDocument();
  });
});
