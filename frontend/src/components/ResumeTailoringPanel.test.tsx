import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { AppSettings, ResumeTailoring } from "../api/types";
import ResumeCard from "./ResumeCard";
import ResumeTailoringPanel from "./ResumeTailoringPanel";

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

const report: ResumeTailoring = {
  source: "llm",
  matched_keywords: ["Python"],
  missing_keywords: ["Kubernetes"],
  bullet_suggestions: [{ original: "Built APIs", suggested: "Built scalable APIs" }],
  cover_letter: "Dear team,\n[Your name]",
  note: null,
};

afterEach(() => vi.restoreAllMocks());

describe("ResumeTailoringPanel", () => {
  it("shows gaps, rewrites and the cover letter after generating", async () => {
    const tailor = vi.spyOn(api, "tailorResume").mockResolvedValue(report);
    wrap(<ResumeTailoringPanel applicationId={3} />);

    await userEvent.click(screen.getByRole("button", { name: "Generate suggestions" }));
    expect(tailor).toHaveBeenCalledWith(3);
    expect(await screen.findByText("Kubernetes")).toBeInTheDocument();
    expect(screen.getByText("Built scalable APIs")).toBeInTheDocument();
    expect(screen.getByText(/Dear team/)).toBeInTheDocument();
    expect(screen.getByText(/check every line/)).toBeInTheDocument();
  });

  it("shows the keyword-only note and no AI sections in fallback mode", async () => {
    vi.spyOn(api, "tailorResume").mockResolvedValue({
      ...report,
      source: "keywords",
      bullet_suggestions: [],
      cover_letter: null,
      note: "No AI provider is configured, so this is a keyword-gap report only.",
    });
    wrap(<ResumeTailoringPanel applicationId={3} />);
    await userEvent.click(screen.getByRole("button", { name: "Generate suggestions" }));

    expect(await screen.findByText(/keyword-gap report only/)).toBeInTheDocument();
    expect(screen.queryByText("Cover letter draft")).not.toBeInTheDocument();
    expect(screen.queryByText(/check every line/)).not.toBeInTheDocument();
  });

  it("surfaces an error such as a missing resume", async () => {
    vi.spyOn(api, "tailorResume").mockRejectedValue(
      new Error("Add your resume in Settings first")
    );
    wrap(<ResumeTailoringPanel applicationId={3} />);
    await userEvent.click(screen.getByRole("button", { name: "Generate suggestions" }));
    expect(await screen.findByText(/Add your resume in Settings first/)).toBeInTheDocument();
  });
});

describe("ResumeCard", () => {
  const settings = { resume_text: "old" } as AppSettings;

  it("saves edited text and keeps Save disabled until something changes", async () => {
    const update = vi.spyOn(api, "updateSettings").mockResolvedValue(settings);
    wrap(<ResumeCard settings={settings} />);

    const save = screen.getByRole("button", { name: "Save resume" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Base resume"), " more");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    expect(update).toHaveBeenCalledWith({ resume_text: "old more" });
  });
});
