import { expect, it } from "vitest";
import html from "../index.html?raw";

it("loads startup scripts from same-origin files under the desktop script-src policy", () => {
  const doc = new DOMParser().parseFromString(html, "text/html");
  expect(doc.scripts.length).toBeGreaterThan(0);
  for (const script of Array.from(doc.scripts)) {
    const src = script.getAttribute("src");
    expect(src).toBeTruthy();
    expect(new URL(src!, location.href).origin).toBe(location.origin);
    expect(script.textContent?.trim()).toBe("");
  }
});
