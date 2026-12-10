import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { Interview, Suggestion } from "../api/types";
import InterviewSuggestionCard from "./InterviewSuggestionCard";
import InterviewsPanel from "./InterviewsPanel";
import UpcomingInterviews from "./UpcomingInterviews";

const interview: Interview = {
  id: 4,
  application_id: 9,
  scheduled_at: "2026-03-09T18:00:00Z",
  timezone: "America/New_York",
  duration_minutes: 45,
  kind: "technical",
  location: "HQ",
  video_link: "https://acme.zoom.us/j/1",
  notes: "Bring laptop",
  created_at: "2026-03-01T00:00:00",
  updated_at: "2026-03-01T00:00:00",
};

function wrap(node: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>
  );
}

afterEach(() => vi.restoreAllMocks());

describe("InterviewsPanel", () => {
  it("lists interviews in their own zone with a calendar download", async () => {
    vi.spyOn(api, "listApplicationInterviews").mockResolvedValue([interview]);
    wrap(<InterviewsPanel applicationId={9} />);

    expect(await screen.findByText(/Mon, Mar 9, 2:00 PM EDT/)).toBeInTheDocument();
    expect(screen.getByText(/Technical · 45 min/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add to calendar" })).toHaveAttribute(
      "href",
      "/api/interviews/4/ics"
    );
    expect(screen.getByRole("link", { name: "Join link" })).toHaveAttribute(
      "href",
      "https://acme.zoom.us/j/1"
    );
  });

  it("creates an interview, converting the wall-clock time in the chosen zone", async () => {
    vi.spyOn(api, "listApplicationInterviews").mockResolvedValue([]);
    const create = vi.spyOn(api, "createInterview").mockResolvedValue(interview);
    wrap(<InterviewsPanel applicationId={9} />);

    await userEvent.click(await screen.findByRole("button", { name: "Add interview" }));
    await userEvent.type(screen.getByLabelText("Date and time"), "2026-03-09T14:00");
    const zone = screen.getByLabelText("Timezone");
    await userEvent.clear(zone);
    await userEvent.type(zone, "America/New_York");
    await userEvent.selectOptions(screen.getByLabelText("Type"), "phone");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(create).toHaveBeenCalledWith(9, {
      scheduled_at: "2026-03-09T18:00:00.000Z",
      timezone: "America/New_York",
      duration_minutes: 60,
      kind: "phone",
      location: null,
      video_link: null,
      notes: null,
    });
  });

  it("validates before sending", async () => {
    vi.spyOn(api, "listApplicationInterviews").mockResolvedValue([]);
    const create = vi.spyOn(api, "createInterview");
    wrap(<InterviewsPanel applicationId={9} />);

    await userEvent.click(await screen.findByRole("button", { name: "Add interview" }));
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByText("Pick a date and time.")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Date and time"), "2026-03-09T14:00");
    await userEvent.type(screen.getByLabelText("Video link"), "javascript:alert(1)");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByText(/must start with http/)).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("edits with the stored zone's wall-clock time and deletes", async () => {
    vi.spyOn(api, "listApplicationInterviews").mockResolvedValue([interview]);
    const update = vi.spyOn(api, "updateInterview").mockResolvedValue(interview);
    const del = vi.spyOn(api, "deleteInterview").mockResolvedValue({ message: "ok" });
    wrap(<InterviewsPanel applicationId={9} />);

    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.getByLabelText("Date and time")).toHaveValue("2026-03-09T14:00");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(update).toHaveBeenCalledWith(
      4,
      expect.objectContaining({ scheduled_at: "2026-03-09T18:00:00.000Z", kind: "technical" })
    );

    await userEvent.click(await screen.findByRole("button", { name: /Delete interview/ }));
    expect(del).toHaveBeenCalledWith(4);
  });
});

describe("UpcomingInterviews", () => {
  it("lists upcoming interviews and links the combined calendar", async () => {
    vi.spyOn(api, "listUpcomingInterviews").mockResolvedValue([
      { ...interview, company: "Acme", title: "SWE" },
    ]);
    wrap(<UpcomingInterviews />);

    expect(await screen.findByRole("link", { name: "Acme" })).toHaveAttribute(
      "href",
      "/applications/9"
    );
    expect(screen.getByText(/Mon, Mar 9, 2:00 PM EDT/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Download calendar/ })).toHaveAttribute(
      "href",
      "/api/interviews/calendar.ics"
    );
  });

  it("renders nothing when there are none", async () => {
    const spy = vi.spyOn(api, "listUpcomingInterviews").mockResolvedValue([]);
    wrap(<UpcomingInterviews />);
    await vi.waitFor(() => expect(spy).toHaveBeenCalled());
    expect(screen.queryByText("Upcoming interviews")).not.toBeInTheDocument();
  });
});

const suggestion: Suggestion = {
  id: 12,
  application_id: 9,
  kind: "interview_time",
  status: "pending",
  suggested_status: null,
  summary: "2 interview times proposed by Acme",
  confidence: 90,
  company: "Acme",
  title: "SWE",
  email_subject: "Interview with Acme",
  email_sender: "jobs@acme.com",
  email_snippet: null,
  email_date: null,
  created_at: "2026-03-02T00:00:00",
  proposed_interviews: [
    {
      local: "2026-03-10T14:00:00",
      timezone: "America/New_York",
      scheduled_at: "2026-03-10T18:00:00Z",
      duration_minutes: null,
      kind: "video",
      video_link: "https://acme.zoom.us/j/555",
    },
    {
      local: "2026-03-11T10:00:00",
      timezone: null,
      scheduled_at: null,
      duration_minutes: 60,
      kind: null,
      video_link: null,
    },
  ],
};

describe("InterviewSuggestionCard", () => {
  it("creates nothing until confirmed, then sends the chosen time", async () => {
    const confirm = vi.spyOn(api, "confirmInterviewSuggestion").mockResolvedValue(interview);
    wrap(<InterviewSuggestionCard suggestion={suggestion} />);

    expect(confirm).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Date and time")).toHaveValue("2026-03-10T14:00");
    expect(screen.getByLabelText("Video link")).toHaveValue("https://acme.zoom.us/j/555");
    await userEvent.click(screen.getByRole("button", { name: "Confirm interview" }));

    expect(confirm).toHaveBeenCalledWith(
      12,
      expect.objectContaining({
        scheduled_at: "2026-03-10T18:00:00.000Z",
        timezone: "America/New_York",
        application_id: 9,
      })
    );
  });

  it("lets the user pick another proposal and fill in a missing timezone", async () => {
    vi.spyOn(api, "confirmInterviewSuggestion").mockResolvedValue(interview);
    wrap(<InterviewSuggestionCard suggestion={suggestion} />);

    await userEvent.click(screen.getAllByRole("radio")[1]);
    expect(screen.getByLabelText("Date and time")).toHaveValue("2026-03-11T10:00");
    expect(screen.getByText(/no timezone in email/)).toBeInTheDocument();
  });

  it("requires an application when the email isn't matched, and can be dismissed", async () => {
    vi.spyOn(api, "listApplications").mockResolvedValue([
      { id: 3, company: "Acme", title: "SWE" } as never,
    ]);
    const reject = vi.spyOn(api, "rejectSuggestion").mockResolvedValue({ message: "ok" });
    wrap(<InterviewSuggestionCard suggestion={{ ...suggestion, application_id: null }} />);

    expect(screen.getByRole("button", { name: "Confirm interview" })).toBeDisabled();
    await screen.findByText("Acme — SWE", {}, { timeout: 5000 });
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(reject).toHaveBeenCalledWith(12);
  });
});
