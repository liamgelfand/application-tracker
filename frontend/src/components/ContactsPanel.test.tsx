import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { Contact } from "../api/types";
import ContactsPanel from "./ContactsPanel";

const jane: Contact = {
  id: 1,
  name: "Jane Doe",
  email: "jane@acme.com",
  phone: null,
  company: "Acme",
  role: null,
  linkedin: null,
  notes: null,
  created_at: "2026-01-01T00:00:00",
  application_count: 1,
};
const bob: Contact = { ...jane, id: 2, name: "Bob Ray", email: null, application_count: 0 };

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ContactsPanel applicationId={9} />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

function mockLists() {
  vi.spyOn(api, "listApplicationContacts").mockResolvedValue([
    { contact: jane, relationship: "recruiter" },
  ]);
  vi.spyOn(api, "listContacts").mockResolvedValue({
    items: [jane, bob],
    total: 2,
    limit: 200,
    offset: 0,
  });
}

afterEach(() => vi.restoreAllMocks());

describe("ContactsPanel", () => {
  it("lists linked contacts and offers only unlinked ones to link", async () => {
    mockLists();
    renderPanel();

    expect(await screen.findByRole("link", { name: "Jane Doe" })).toHaveAttribute(
      "href",
      "/contacts/1"
    );
    expect(screen.getByText("· recruiter")).toBeInTheDocument();
    const options = await screen.findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Link a contact…", "Bob Ray (Acme)"]);
  });

  it("links the chosen contact with the typed relationship", async () => {
    mockLists();
    const link = vi.spyOn(api, "linkContact").mockResolvedValue({ ...bob, applications: [] });
    renderPanel();

    await screen.findByRole("option", { name: "Bob Ray (Acme)" });
    await userEvent.selectOptions(screen.getByLabelText("Contact to link"), "2");
    const rel = screen.getByLabelText("Relationship");
    await userEvent.clear(rel);
    await userEvent.type(rel, "referral");
    await userEvent.click(screen.getByRole("button", { name: "Link" }));

    expect(link).toHaveBeenCalledWith(2, 9, "referral");
  });

  it("unlinks a contact", async () => {
    mockLists();
    const unlink = vi.spyOn(api, "unlinkContact").mockResolvedValue({ ...jane, applications: [] });
    renderPanel();

    await userEvent.click(await screen.findByRole("button", { name: "Unlink Jane Doe" }));
    expect(unlink).toHaveBeenCalledWith(1, 9);
  });

  it("opens the draft modal for a contact and for the application", async () => {
    mockLists();
    const gen = vi.spyOn(api, "generateFollowUpDraft").mockResolvedValue({
      to: null,
      subject: "S",
      body: "B",
      source: "template",
      note: null,
    });
    renderPanel();

    await userEvent.click(await screen.findByRole("button", { name: "Draft email" }));
    expect(await screen.findByText("Follow-up email draft")).toBeInTheDocument();
    expect(gen).toHaveBeenCalledWith(9, 1);

    await userEvent.click(screen.getByText("✕"));
    await userEvent.click(screen.getByRole("button", { name: "Draft follow-up email" }));
    expect(gen).toHaveBeenLastCalledWith(9, null);
  });
});
