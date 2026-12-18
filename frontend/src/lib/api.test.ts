import { beforeEach, describe, expect, test, vi } from "vitest";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock("axios", () => ({
  default: {
    create: () => ({
      get,
      post: vi.fn(),
      put: vi.fn(),
      delete: vi.fn(),
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    }),
  },
}));

import { listAllReports } from "./api";

const rows = (start: number, count: number) =>
  Array.from({ length: count }, (_, i) => ({ id: `r-${start + i}` }));

describe("listAllReports", () => {
  beforeEach(() => get.mockReset());

  test("follows X-Total-Count across pages", async () => {
    get
      .mockResolvedValueOnce({ data: rows(0, 500), headers: { "x-total-count": "620" } })
      .mockResolvedValueOnce({ data: rows(500, 120), headers: { "x-total-count": "620" } });

    const all = await listAllReports();

    expect(all).toHaveLength(620);
    expect(get).toHaveBeenNthCalledWith(1, "/reports", { params: { limit: 500, offset: 0 } });
    expect(get).toHaveBeenNthCalledWith(2, "/reports", { params: { limit: 500, offset: 500 } });
  });

  test("stops after a short page when the header is missing", async () => {
    get.mockResolvedValueOnce({ data: rows(0, 3), headers: {} });
    expect(await listAllReports()).toHaveLength(3);
    expect(get).toHaveBeenCalledTimes(1);
  });
});
