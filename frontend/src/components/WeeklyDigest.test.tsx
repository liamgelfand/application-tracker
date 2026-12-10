import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { makeDigest } from "../test/fixtures";
import WeeklyDigest from "./WeeklyDigest";

describe("WeeklyDigest", () => {
  it("shows the counts and links to what needs attention", () => {
    render(
      <MemoryRouter>
        <WeeklyDigest
          digest={makeDigest({
            new_applications: 4,
            follow_ups_due: 2,
            pending_review: 1,
            newly_ghosted: 3,
            recent_changes: [
              {
                application_id: 7,
                company: "Acme",
                title: "SWE",
                from_status: "applied",
                to_status: "ghosted",
                source: "system",
                created_at: "2026-06-07T00:00:00Z",
              },
            ],
          })}
        />
      </MemoryRouter>
    );
    expect(screen.getByText("New applications").previousSibling).toHaveTextContent("4");
    expect(screen.getByText("Newly ghosted").previousSibling).toHaveTextContent("3");
    expect(screen.getByText(/2 follow-ups due/)).toHaveAttribute("href", "/follow-ups");
    expect(screen.getByText(/1 waiting in the review queue/)).toHaveAttribute(
      "href",
      "/review"
    );
    expect(screen.getByText("Acme")).toHaveAttribute("href", "/applications/7");
    expect(screen.getByText(/Applied → Ghosted \(automatic\)/)).toBeInTheDocument();
  });

  it("hides the attention links on a quiet week", () => {
    render(
      <MemoryRouter>
        <WeeklyDigest digest={makeDigest()} />
      </MemoryRouter>
    );
    expect(screen.queryByText(/follow-up/)).not.toBeInTheDocument();
    expect(screen.queryByText(/review queue/)).not.toBeInTheDocument();
  });
});
