import { describe, expect, it } from "vitest";
import { marginText } from "./projectResult";

describe("marginText", () => {
  it("mostra a margem em %, com uma casa", () => {
    expect(marginText("0.8200")).toBe("82,0%");
    expect(marginText("-0.2000")).toBe("-20,0%");
  });

  it("sem receita, não há margem", () => {
    expect(marginText(null)).toBe("—");
  });
});
