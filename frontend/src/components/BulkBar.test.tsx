import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import BulkBar from "./BulkBar";

const tags = [{ id: 7, name: "Remote", color: null, application_count: 0 }];

afterEach(() => vi.restoreAllMocks());

describe("BulkBar", () => {
  it("sends a status change for the selected ids", async () => {
    const onRun = vi.fn();
    render(<BulkBar ids={[1, 2]} tags={tags} busy={false} onRun={onRun} onClear={() => {}} />);
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Set status"), "offer");
    expect(onRun).toHaveBeenCalledWith({ ids: [1, 2], action: "set_status", status: "offer" });
  });

  it("requires a tag to be chosen before add/remove", async () => {
    const onRun = vi.fn();
    render(<BulkBar ids={[1]} tags={tags} busy={false} onRun={onRun} onClear={() => {}} />);
    expect(screen.getByRole("button", { name: "Add tag" })).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Tag"), "7");
    await userEvent.click(screen.getByRole("button", { name: "Add tag" }));
    expect(onRun).toHaveBeenCalledWith({ ids: [1], action: "add_tags", tag_ids: [7] });
  });

  it("deletes only after confirmation", async () => {
    const onRun = vi.fn();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<BulkBar ids={[1, 2]} tags={tags} busy={false} onRun={onRun} onClear={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onRun).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onRun).toHaveBeenCalledWith({ ids: [1, 2], action: "delete" });
  });
});
