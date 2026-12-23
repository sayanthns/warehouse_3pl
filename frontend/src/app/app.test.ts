import { describe, expect, it, vi } from "vitest";
import { findRow } from "./steps";
import { getErrorText } from "./api";
import { formatDate, formatService, isLate } from "./format";
import { getOrigin } from "./platform";
import { createScanReader, hasCode } from "./scan";

describe("handheld scanner", () => {
  const type = (read: ReturnType<typeof createScanReader>, text: string, gap: number) => {
    let at = 1000;
    for (const key of [...text, "Enter"]) read(key, (at += gap));
  };

  it("reads fast keys as one code", () => {
    const onScan = vi.fn();
    const read = createScanReader(onScan);
    type(read, "6281234500017", 10);
    type(read, "A-01-R1", 10);
    expect(onScan.mock.calls).toEqual([["6281234500017"], ["A-01-R1"]]);
  });

  it("ignores a person typing and stray keys before a scan", () => {
    const onScan = vi.fn();
    type(createScanReader(onScan), "hello", 200);
    expect(onScan).not.toHaveBeenCalled();
    const read = createScanReader(onScan);
    read("x", 0);
    type(read, "LOC-1", 10);
    expect(onScan).toHaveBeenCalledWith("LOC-1");
  });
});

it("matches codes without case", () => {
  expect(hasCode({ codes: ["Bin-01"] }, " bin-01 ")).toBe(true);
  expect(hasCode({ codes: ["Bin-01"] }, "bin")).toBe(false);
});

describe("site address", () => {
  it("keeps only the origin", () => expect(getOrigin(" WMS.Company.com/app/home ")).toBe("https://wms.company.com"));
  it.each(["", "http://wms.company.com", "warehouse"])("refuses %j", (text) => expect(() => getOrigin(text)).toThrow());
});

it("shows the server's own message without markup", () => {
  const message = JSON.stringify({ message: "Stock of <b>Speaker</b> is too low" });
  expect(getErrorText({ _server_messages: JSON.stringify([message]) })).toBe("Stock of Speaker is too low");
  expect(getErrorText({ exc_type: "AuthenticationError" })).toBe("Wrong user name or password");
  expect(getErrorText(null)).toContain("tell your supervisor");
});

it("formats dates and services", () => {
  const today = new Date(2026, 11, 23, 23, 30);
  expect(formatDate("2026-12-23", today)).toBe("today");
  expect(formatDate("2026-12-24", today)).toBe("tomorrow");
  expect(formatDate("2027-01-05", today)).toBe("5 Jan");
  expect([isLate("2026-12-22", today), isLate("2026-12-23", today)]).toEqual([true, false]);
  expect(formatService("VAS-Shrink Wrap")).toBe("Shrink Wrap");
});

describe("findRow", () => {
  const row = (name: string, assigned_to: string | null) => ({ name, client: "A", assigned_to, item: { item_code: "KTL", item_name: "Kettle", uom: "Nos", codes: ["KTL", "628"] } });
  const rows = [row("PUT-1", "bilal"), row("PUT-2", null), row("PUT-3", "ravi")];

  it("prefers the user's own task, then a free one", () => {
    expect(findRow(rows, "628", "ravi")?.name).toBe("PUT-3");
    expect(findRow(rows, "628", "huda")?.name).toBe("PUT-2");
  });
  it("finds a task by its number and nothing for an unknown code", () => {
    expect(findRow(rows, "put-1", "ravi")?.name).toBe("PUT-1");
    expect(findRow(rows, "999", "ravi")).toBeUndefined();
  });
});
