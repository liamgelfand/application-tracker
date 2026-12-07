import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { ApplicationDetail, ResearchProposal } from "../api/types";
import ResearchPanel from "./ResearchPanel";

const app: ApplicationDetail = {
  id: 7,
  company: "Acme",
  title: "Unknown",
  location: "NYC",
  url: null,
  source: null,
  salary: null,
  status: "applied",
  description: null,
  skills: null,
  notes: null,
  contact_email: null,
  job_id: null,
  date_applied: null,
  created_at: "2026-01-01T00:00:00",
  updated_at: "2026-01-01T00:00:00",
  events: [],
  related_emails: [],
} as ApplicationDetail;

const proposal: ResearchProposal = {
  source_url: "https://jobs.example.com/1",
  fields: {},
  diff: [
    { field: "title", current: "Unknown", proposed: "Backend Engineer", overwrites: false },
    { field: "location", current: "NYC", proposed: "Remote", overwrites: true },
  ],
};

function renderPanel(onApplied = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ResearchPanel app={app} onApplied={onApplied} />
    </QueryClientProvider>
  );
  return onApplied;
}

afterEach(() => vi.restoreAllMocks());

describe("ResearchPanel", () => {
  it("needs a URL before researching when the app has none", () => {
    renderPanel();
    expect(screen.getByRole("button", { name: "Research this listing" })).toBeDisabled();
  });

  it("previews the diff and applies only the ticked fields", async () => {
    const research = vi.spyOn(api, "researchApplication").mockResolvedValue(proposal);
    const applyResearch = vi
      .spyOn(api, "applyResearch")
      .mockResolvedValue({ ...app, title: "Backend Engineer" });
    const onApplied = renderPanel();

    await userEvent.type(screen.getByLabelText("Listing URL"), "https://jobs.example.com/1");
    await userEvent.click(screen.getByRole("button", { name: "Research this listing" }));

    expect(research).toHaveBeenCalledWith(7, "https://jobs.example.com/1", false);
    expect(await screen.findByText("Backend Engineer")).toBeInTheDocument();
    expect(screen.getByText("replaces your value")).toBeInTheDocument();

    // Empty fields are pre-ticked; replacing user data is opt-in.
    const [titleBox, locationBox] = screen.getAllByRole("checkbox").slice(1);
    expect(titleBox).toBeChecked();
    expect(locationBox).not.toBeChecked();

    await userEvent.click(screen.getByRole("button", { name: "Apply selected" }));
    expect(applyResearch).toHaveBeenCalledWith(
      7,
      { title: "Backend Engineer" },
      false,
      "https://jobs.example.com/1"
    );
    expect(onApplied).toHaveBeenCalled();
  });

  it("shows the server error", async () => {
    vi.spyOn(api, "researchApplication").mockRejectedValue(
      new Error("Refusing to fetch localhost: it resolves to a private address")
    );
    renderPanel();
    await userEvent.type(screen.getByLabelText("Listing URL"), "http://localhost/");
    await userEvent.click(screen.getByRole("button", { name: "Research this listing" }));
    expect(await screen.findByText(/private address/)).toBeInTheDocument();
  });
});
