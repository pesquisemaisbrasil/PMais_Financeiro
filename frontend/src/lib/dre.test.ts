import { describe, expect, it } from "vitest";
import { percentOf, shortMonthYear, yearToDate } from "./dre";

describe("DRE", () => {
  it("abre no ano até hoje", () => {
    expect(yearToDate("2026-11-25")).toEqual({ start: "2026-01-01", end: "2026-11-25" });
    expect(yearToDate("2027-01-02")).toEqual({ start: "2027-01-01", end: "2027-01-02" });
  });

  it("a % é a parte na receita líquida; sem receita líquida ou sem valor, não há %", () => {
    expect(percentOf("150.00", "1000.00")).toBe("15,0%");
    expect(percentOf("-30.00", "1000.00")).toBe("-3,0%");
    expect(percentOf("1200.00", "1000.00")).toBe("120,0%");
    expect(percentOf("150.00", "0.00")).toBeNull();
    expect(percentOf("150.00", "-62.00")).toBeNull();
    expect(percentOf("0.00", "1000.00")).toBeNull();
  });

  it("o mês do cabeçalho é curto, para caberem mais meses na tela", () => {
    expect(shortMonthYear("janeiro/2026")).toBe("jan/26");
    expect(shortMonthYear("março/2027")).toBe("mar/27");
  });
});
