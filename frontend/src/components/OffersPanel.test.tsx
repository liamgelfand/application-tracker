import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import Offers from "../pages/Offers";
import { makeOffer } from "../test/fixtures";
import OfferDeadlines from "./OfferDeadlines";
import OffersPanel, { buildOffer } from "./OffersPanel";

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

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("OffersPanel", () => {
  it("validates before sending, then creates the offer", async () => {
    vi.spyOn(api, "listApplicationOffers").mockResolvedValue([]);
    const create = vi.spyOn(api, "createOffer").mockResolvedValue(makeOffer(1));
    wrap(<OffersPanel applicationId={9} />);

    await userEvent.click(await screen.findByRole("button", { name: "Add offer" }));
    await userEvent.type(screen.getByLabelText("Base salary"), "-5");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByText(/Base salary must be a whole number/)).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();

    await userEvent.clear(screen.getByLabelText("Base salary"));
    await userEvent.type(screen.getByLabelText("Base salary"), "120000");
    await userEvent.type(screen.getByLabelText("PTO days"), "20");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(create).toHaveBeenCalledWith(9, {
      base_salary: 120000,
      bonus: 0,
      equity: 0,
      equity_vest_years: 4,
      sign_on: 0,
      pto_days: 20,
      benefits_notes: null,
      location: null,
      work_mode: null,
      start_date: null,
      deadline: null,
      status: "pending",
    });
  });

  it("rejects bad vesting years and PTO", () => {
    const base = {
      base: "",
      bonus: "",
      equity: "",
      vestYears: "0",
      signOn: "",
      pto: "",
      benefits: "",
      location: "",
      workMode: "" as const,
      startDate: "",
      deadline: "",
      status: "pending" as const,
    };
    expect(buildOffer(base)).toMatch(/Vesting years/);
    expect(buildOffer({ ...base, vestYears: "4", pto: "400" })).toMatch(/PTO days/);
  });
});

describe("Offers page", () => {
  it("ranks offers by the weighted score and updates when weights change", async () => {
    vi.spyOn(api, "listOffers").mockResolvedValue([
      makeOffer(1, { company: "Cash Co", first_year_total: 200000, work_mode: "onsite" }),
      makeOffer(2, { company: "Remote Co", first_year_total: 100000, work_mode: "remote" }),
    ]);
    wrap(<Offers />);

    const headers = async () =>
      (await screen.findAllByRole("columnheader")).map((h) => h.textContent);
    expect((await headers()).slice(1)).toEqual([
      expect.stringContaining("Cash Co"),
      expect.stringContaining("Remote Co"),
    ]);

    const flex = screen.getByLabelText(/Remote flexibility/);
    const total = screen.getByLabelText(/First-year total comp/);
    // Range inputs: set values directly through the change event.
    const { fireEvent } = await import("@testing-library/react");
    fireEvent.change(total, { target: { value: "0" } });
    fireEvent.change(screen.getByLabelText(/Base salary/), { target: { value: "0" } });
    fireEvent.change(flex, { target: { value: "10" } });

    expect((await headers()).slice(1)[0]).toContain("Remote Co");
    expect(JSON.parse(localStorage.getItem("offerWeights")!).flexibility).toBe(10);
  });
});

describe("OfferDeadlines", () => {
  it("highlights open offers with a passed deadline and hides when none", async () => {
    vi.spyOn(api, "listOffers").mockResolvedValue([
      makeOffer(1, { company: "Late Co", deadline: "2000-01-01" }),
      makeOffer(2, { company: "Done Co", deadline: "2000-01-01", status: "accepted" }),
    ]);
    wrap(<OfferDeadlines />);
    expect(await screen.findByText("Late Co")).toBeInTheDocument();
    expect(screen.queryByText("Done Co")).not.toBeInTheDocument();
  });
});
