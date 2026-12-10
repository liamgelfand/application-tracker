import { describe, expect, it } from "vitest";
import { mailtoUrl } from "./mailto";

describe("mailtoUrl", () => {
  it("encodes subject and body, keeping the address readable", () => {
    const url = mailtoUrl("jane@acme.com", "Re: SWE & more", "Hi,\nThanks!");
    expect(url).toBe(
      "mailto:jane@acme.com?subject=Re%3A%20SWE%20%26%20more&body=Hi%2C%0AThanks!"
    );
  });

  it("omits the recipient when there is none", () => {
    expect(mailtoUrl(null, "S", "B")).toBe("mailto:?subject=S&body=B");
  });
});
