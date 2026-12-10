import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { TagChip, TagChips } from "./TagChip";

const tag = { id: 1, name: "Remote", color: "#aabbcc" };

describe("TagChip", () => {
  it("renders the name without a remove button by default", () => {
    render(<TagChip tag={tag} />);
    expect(screen.getByText("Remote")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("calls onRemove from an accessible button", async () => {
    const onRemove = vi.fn();
    render(<TagChip tag={tag} onRemove={onRemove} />);
    await userEvent.click(screen.getByRole("button", { name: "Remove tag Remote" }));
    expect(onRemove).toHaveBeenCalledOnce();
  });

  it("TagChips renders nothing for an empty list", () => {
    const { container } = render(<TagChips tags={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
