import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { Contact } from "../api/types";
import Contacts from "./Contacts";

function contact(id: number, name: string): Contact {
  return {
    id,
    name,
    email: `${name.toLowerCase()}@acme.com`,
    phone: null,
    company: "Acme",
    role: "Recruiter",
    linkedin: null,
    notes: null,
    created_at: "2026-01-01T00:00:00",
    application_count: 2,
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Contacts />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

afterEach(() => vi.restoreAllMocks());

describe("Contacts page", () => {
  it("lists contacts and pages through them", async () => {
    const list = vi.spyOn(api, "listContacts").mockImplementation(async (p) => ({
      items: [contact(p?.offset ? 26 : 1, p?.offset ? "Zed" : "Ann")],
      total: 30,
      limit: 25,
      offset: p?.offset ?? 0,
    }));
    renderPage();

    expect(await screen.findByRole("link", { name: "Ann" })).toHaveAttribute("href", "/contacts/1");
    expect(screen.getByText("Page 1 of 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByRole("link", { name: "Zed" })).toBeInTheDocument();
    expect(list).toHaveBeenLastCalledWith({ search: "", limit: 25, offset: 25 });
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("searches from the first page", async () => {
    const list = vi.spyOn(api, "listContacts").mockResolvedValue({
      items: [],
      total: 0,
      limit: 25,
      offset: 0,
    });
    renderPage();

    await userEvent.type(await screen.findByLabelText("Search contacts"), "100%");
    expect(await screen.findByText("No contacts match your search.")).toBeInTheDocument();
    expect(list).toHaveBeenLastCalledWith({ search: "100%", limit: 25, offset: 0 });
  });

  it("creates a contact, sending blank optionals as null", async () => {
    vi.spyOn(api, "listContacts").mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
    const create = vi
      .spyOn(api, "createContact")
      .mockResolvedValue({ ...contact(5, "Pat"), applications: [] });
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Add contact" }));
    await userEvent.type(screen.getByLabelText("Name"), "Pat Lee");
    await userEvent.type(screen.getByLabelText("Email"), "pat@acme.com");
    const submit = screen.getAllByRole("button", { name: "Add contact" }).at(-1)!;
    await userEvent.click(submit);

    expect(create).toHaveBeenCalledWith({
      name: "Pat Lee",
      email: "pat@acme.com",
      phone: null,
      company: null,
      role: null,
      linkedin: null,
      notes: null,
    });
  });

  it("previews suggestions and confirms only the ticked ones", async () => {
    vi.spyOn(api, "listContacts").mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
    const suggestions = [
      {
        email: "pat@acme.com",
        name: "Pat Lee",
        company: "Acme",
        relationship: "recruiter",
        application_ids: [1, 2],
        existing_contact_id: null,
      },
      {
        email: "sam@beta.com",
        name: "Sam Roe",
        company: "Beta",
        relationship: "recruiter",
        application_ids: [3],
        existing_contact_id: 4,
      },
    ];
    vi.spyOn(api, "previewContactSuggestions").mockResolvedValue(suggestions);
    const confirm = vi
      .spyOn(api, "confirmContactSuggestions")
      .mockResolvedValue({ created: 1, linked: 2 });
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Find from emails" }));
    expect(await screen.findByText("Pat Lee")).toBeInTheDocument();
    expect(screen.getByText(/Existing contact/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("checkbox", { name: /Sam Roe/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add 1 selected" }));

    expect(confirm).toHaveBeenCalledWith([suggestions[0]]);
    expect(await screen.findByText("Added 1 contact(s) and 2 link(s).")).toBeInTheDocument();
  });
});
