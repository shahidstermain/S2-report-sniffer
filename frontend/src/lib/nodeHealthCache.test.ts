import { beforeEach, describe, expect, it } from "vitest";
import {
  NODE_HEALTH_CACHE_MAX_ENTRIES,
  clearNodeHealthCache,
  nodeHealthCache,
} from "./nodeHealthCache";

describe("nodeHealthCache", () => {
  beforeEach(() => {
    nodeHealthCache.clear();
  });

  it("is bounded so many opened reports cannot grow memory without limit", () => {
    for (let i = 0; i < NODE_HEALTH_CACHE_MAX_ENTRIES + 5; i += 1) {
      nodeHealthCache.set(`report-${i}`, { nodes: [] });
    }

    expect(nodeHealthCache.size).toBe(NODE_HEALTH_CACHE_MAX_ENTRIES);
    expect(nodeHealthCache.has("report-0")).toBe(false);
    expect(nodeHealthCache.has(`report-${NODE_HEALTH_CACHE_MAX_ENTRIES + 4}`)).toBe(true);
  });

  it("clearNodeHealthCache drops only the given report", () => {
    nodeHealthCache.set("report-a", { nodes: [] });
    nodeHealthCache.set("report-b", { nodes: [] });

    clearNodeHealthCache("report-a");

    expect(nodeHealthCache.has("report-a")).toBe(false);
    expect(nodeHealthCache.has("report-b")).toBe(true);
  });

  it("clearNodeHealthCache ignores a missing report id", () => {
    nodeHealthCache.set("report-a", { nodes: [] });

    expect(() => clearNodeHealthCache(null)).not.toThrow();
    expect(() => clearNodeHealthCache(undefined)).not.toThrow();
    expect(nodeHealthCache.size).toBe(1);
  });
});
