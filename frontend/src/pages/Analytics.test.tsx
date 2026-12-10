import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Analytics as AnalyticsData } from "../api/types";
import { api } from "../api/client";
import Analytics, { formatSalary } from "./Analytics";

vi.mock("../api/client", () => ({
  api: { getAnalytics: vi.fn() },
}));

const getAnalytics = vi.mocked(api.getAnalytics);

function makeData(overrides: Partial<AnalyticsData> = {}): AnalyticsData {
  const stages = ["applied", "online_assessment", "phone_screen", "interview", "offer"] as const;
  return {
    total: 6,
    submitted: 6,
    active: 3,
    status_counts: {
      saved: 0,
      applied: 3,
      online_assessment: 0,
      phone_screen: 0,
      interview: 1,
      offer: 0,
      rejected: 2,
      ghosted: 0,
      accepted: 0,
    },
    response_count: 3,
    oa_count: 0,
    interview_count: 1,
    offer_count: 0,
    ghost_count: 0,
    response_rate: 50,
    oa_rate: 0,
    interview_rate: 16.7,
    offer_rate: 0,
    ghost_rate: 0,
    avg_days_to_response: 6.5,
    avg_days_to_oa: null,
    avg_days_to_interview: 9,
    avg_days_to_offer: null,
    funnel: [],
    rejection_by_stage: [],
    by_source: [],
    by_company: [],
    over_time: [],
    range: "all",
    range_start: null,
    median_days_to_response: 4,
    stage_funnel: [
      { stage: "applied", label: "Applied", count: 6, rate: 100, conversion: null },
      { stage: "phone_screen", label: "Phone screen", count: 2, rate: 33.3, conversion: 33.3 },
    ],
    time_in_stage: stages.map((stage, i) => ({
      stage,
      label: stage,
      n: i === 0 ? 3 : 0,
      median_days: i === 0 ? 4 : null,
      avg_days: i === 0 ? 5.5 : null,
    })),
    source_min_sample: 5,
    source_effectiveness: [
      {
        source: "LinkedIn",
        submitted: 5,
        response_rate: 40,
        oa_rate: 0,
        interview_rate: 20,
        offer_rate: 0,
        assessments: 0,
        interviews: 1,
        offers: 0,
        low_sample: false,
      },
      {
        source: "Referral",
        submitted: 1,
        response_rate: 100,
        oa_rate: 0,
        interview_rate: 0,
        offer_rate: 0,
        assessments: 0,
        interviews: 0,
        offers: 0,
        low_sample: true,
      },
    ],
    salary: {
      parsed_count: 3,
      unparseable_count: 1,
      missing_count: 2,
      median: 120000,
      mean: 118000,
      min: 100000,
      max: 135000,
      p25: 110000,
      p75: 127500,
      distribution: [
        { min: 100000, max: 125000, count: 2 },
        { min: 125000, max: 150000, count: 1 },
      ],
    },
    ...overrides,
  };
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Analytics />
    </QueryClientProvider>,
  );
}

describe("Analytics page", () => {
  beforeEach(() => {
    getAnalytics.mockReset();
  });

  it("renders stage funnel, time in stage, sources and salary", async () => {
    getAnalytics.mockResolvedValue(makeData());
    renderPage();

    expect(await screen.findByText("Stage-to-stage funnel")).toBeInTheDocument();
    expect(screen.getByText("33.3% from applied")).toBeInTheDocument();
    expect(screen.getByText("Time in stage")).toBeInTheDocument();
    expect(screen.getByText("Median days to response")).toBeInTheDocument();
    expect(screen.getByText("Source effectiveness")).toBeInTheDocument();
    expect(screen.getByText("1*")).toBeInTheDocument(); // low-sample source marker
    expect(screen.getByText("$120k")).toBeInTheDocument();
    expect(screen.getByText("$100k–$125k")).toBeInTheDocument();
    expect(
      screen.getByText("Not included: 1 unparseable, 2 without a salary."),
    ).toBeInTheDocument();
  });

  it("refetches with the selected date range", async () => {
    getAnalytics.mockResolvedValue(makeData());
    renderPage();
    await screen.findByText("Stage-to-stage funnel");
    expect(getAnalytics).toHaveBeenLastCalledWith("all");

    getAnalytics.mockResolvedValue(makeData({ total: 0, submitted: 0, range: "30d" }));
    await userEvent.click(screen.getByRole("button", { name: "30 days" }));

    expect(getAnalytics).toHaveBeenLastCalledWith("30d");
    expect(
      await screen.findByText("No applications in this date range."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "30 days" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("handles a response with no salary data", async () => {
    getAnalytics.mockResolvedValue(
      makeData({
        salary: {
          parsed_count: 0,
          unparseable_count: 0,
          missing_count: 6,
          median: null,
          mean: null,
          min: null,
          max: null,
          p25: null,
          p75: null,
          distribution: [],
        },
      }),
    );
    renderPage();
    expect(
      await screen.findByText("No parseable salaries yet (6 without a salary)."),
    ).toBeInTheDocument();
  });
});

describe("formatSalary", () => {
  it("formats thousands and millions", () => {
    expect(formatSalary(104000)).toBe("$104k");
    expect(formatSalary(1_200_000)).toBe("$1.2M");
  });
});
