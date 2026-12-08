import { beforeEach, describe, expect, it, vi } from "vitest";
import { asPageSize, pageSizeLabel, readPageSize, savePageSize } from "./page-size";

describe("contas por página (reunião de 04/12/2026)", () => {
  beforeEach(() => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    });
  });

  it("12 por padrão; 0 é Todas (Todos para títulos)", () => {
    expect(readPageSize("contas-a-pagar", 7)).toBe(12);
    expect(pageSizeLabel(12)).toBe("12 por página");
    expect(pageSizeLabel(0)).toBe("Todas");
    expect(pageSizeLabel(0, "Todos")).toBe("Todos");
    expect(pageSizeLabel(50, "Todos")).toBe("50 por página");
  });

  it("guarda por tela e por pessoa", () => {
    savePageSize("contas-a-pagar", 7, 0);
    expect(readPageSize("contas-a-pagar", 7)).toBe(0);
    expect(readPageSize("contas-a-receber", 7)).toBe(12);
    // o computador do financeiro é dividido: a escolha de uma pessoa não vale para a próxima
    expect(readPageSize("contas-a-pagar", 8)).toBe(12);
  });

  it("ignora o que não é uma das opções, escrita igual", () => {
    localStorage.setItem("financeiro:por-pagina:contas-a-receber:7", "37");
    expect(readPageSize("contas-a-receber", 7)).toBe(12);
    expect(asPageSize("100")).toBe(100);
    expect(asPageSize(50)).toBe(50);
    expect(asPageSize("0")).toBe(0);
    for (const value of ["todas", "", " ", "0.0", "-0", "0x0", null, undefined]) expect(asPageSize(value)).toBe(12);
  });
});
