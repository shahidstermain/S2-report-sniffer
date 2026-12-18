import { describe, expect, it } from "vitest";
import { LruCache } from "./lruCache";

describe("LruCache", () => {
  it("evicts the least recently used entry beyond the cap", () => {
    const cache = new LruCache<number>(2);
    cache.set("a", 1);
    cache.set("b", 2);
    cache.set("c", 3);

    expect(cache.size).toBe(2);
    expect(cache.has("a")).toBe(false);
    expect(cache.get("b")).toBe(2);
    expect(cache.get("c")).toBe(3);
  });

  it("refreshes recency on read so a hot entry survives eviction", () => {
    const cache = new LruCache<number>(2);
    cache.set("a", 1);
    cache.set("b", 2);
    expect(cache.get("a")).toBe(1);

    cache.set("c", 3);

    expect(cache.has("a")).toBe(true);
    expect(cache.has("b")).toBe(false);
  });

  it("overwriting a key does not grow the cache", () => {
    const cache = new LruCache<string>(2);
    cache.set("a", "first");
    cache.set("a", "second");
    cache.set("b", "other");

    expect(cache.size).toBe(2);
    expect(cache.get("a")).toBe("second");
  });

  it("delete and clear remove entries", () => {
    const cache = new LruCache<number>(3);
    cache.set("a", 1);
    cache.set("b", 2);

    expect(cache.delete("a")).toBe(true);
    expect(cache.has("a")).toBe(false);

    cache.clear();
    expect(cache.size).toBe(0);
  });

  it("rejects a non-positive or non-integer cap", () => {
    expect(() => new LruCache<number>(0)).toThrow(RangeError);
    expect(() => new LruCache<number>(1.5)).toThrow(RangeError);
  });
});
