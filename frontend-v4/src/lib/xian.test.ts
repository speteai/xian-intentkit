import { describe, expect, it } from "vitest";
import { indexedFilterError } from "./xian";

describe("indexed event filters", () => {
  it("allows up to three distinct field names, literal values and empty strings", () => {
    expect(indexedFilterError([])).toBeNull();
    expect(indexedFilterError([["to", "bob"], ["from", ""], ["tag", "雪".repeat(341)]])).toBeNull();
  });

  it("prevents duplicate names, blank keys, excess fields and oversized UTF-8 values", () => {
    expect(indexedFilterError([["to", "bob"], ["to", "alice"]])).toMatch(/once/i);
    expect(indexedFilterError([[" ", "alice"]])).toMatch(/name/i);
    expect(indexedFilterError([["a", ""], ["b", ""], ["c", ""], ["d", ""]])).toMatch(/three/i);
    expect(indexedFilterError([["tag", "雪".repeat(342)]])).toMatch(/bytes/i);
  });
});
