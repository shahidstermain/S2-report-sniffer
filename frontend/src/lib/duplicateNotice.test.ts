import { describe, expect, test } from "vitest";
import {
  buildDuplicateNotice,
  duplicateNoticeDetail,
  duplicateNoticePhase,
  duplicateRefLabel,
} from "./duplicateNotice";

const ID_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const ID_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const NEW_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";

describe("duplicate notice", () => {
  test("returns null for a new Cluster Report", () => {
    expect(
      buildDuplicateNotice({ id: NEW_ID, duplicate_of: [], replaces_report_ids: [] }, "r.zip")
    ).toBeNull();
    expect(buildDuplicateNotice(undefined, "r.zip")).toBeNull();
  });

  test("builds a replace notice naming every matched analysis", () => {
    const notice = buildDuplicateNotice(
      {
        id: NEW_ID,
        duplicate_of: [
          { id: ID_A, report_name: "one.zip" },
          { id: ID_B, report_name: "two.zip" },
        ],
        will_replace_duplicates: true,
        replaces_report_ids: [ID_A, ID_B],
      },
      "again.zip"
    );
    expect(notice?.kind).toBe("replace");
    expect(duplicateRefLabel(notice!.existing[0])).toBe("one.zip (aaaaaaaa)");
    expect(duplicateNoticeDetail(notice!)).toContain("2 existing analyses match");
    expect(duplicateNoticeDetail(notice!)).toContain("will be replaced once the new analysis is ready");
  });

  test("builds a kept notice when replacement is off", () => {
    const notice = buildDuplicateNotice(
      {
        id: NEW_ID,
        duplicate_of: [{ id: ID_A, report_name: "one.zip" }],
        will_replace_duplicates: false,
        replaces_report_ids: [],
      },
      "again.zip"
    );
    expect(notice?.kind).toBe("kept");
    expect(duplicateNoticeDetail(notice!)).toContain("replace_duplicates=false");
    expect(duplicateNoticeDetail(notice!)).not.toContain("will be replaced");
  });

  test("falls back to replaces_report_ids from older backends", () => {
    const notice = buildDuplicateNotice({ id: NEW_ID, replaces_report_ids: [ID_A] }, "r.zip");
    expect(notice?.kind).toBe("replace");
    expect(notice?.existing).toEqual([{ id: ID_A }]);
    expect(duplicateRefLabel(notice!.existing[0])).toBe("Cluster Report (aaaaaaaa)");
  });

  test("phase follows the new analysis status", () => {
    const notice = buildDuplicateNotice({ id: NEW_ID, replaces_report_ids: [ID_A] }, "r.zip")!;
    expect(duplicateNoticePhase(notice, [])).toBe("pending");
    expect(duplicateNoticePhase(notice, [{ id: NEW_ID, status: "processing" }])).toBe("pending");
    expect(duplicateNoticePhase(notice, [{ id: NEW_ID, status: "ready" }])).toBe("replaced");
    expect(duplicateNoticePhase(notice, [{ id: NEW_ID, status: "error" }])).toBe("failed");
  });
});
