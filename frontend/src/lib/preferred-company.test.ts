import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  defaultCompanyId,
  readPreferredCompany,
  savePreferredCompany,
  unitsOfCompanyFirst,
} from "./preferred-company";

describe("empresa preferida", () => {
  beforeEach(() => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    });
  });

  it("guarda por pessoa, volta a todas com vazio e ignora lixo", () => {
    savePreferredCompany(7, "3");
    expect(readPreferredCompany(7)).toBe("3");
    expect(readPreferredCompany(8)).toBe("");
    savePreferredCompany(7, "");
    expect(readPreferredCompany(7)).toBe("");
    localStorage.setItem("financeiro:empresa-preferida:7", "1,2");
    expect(readPreferredCompany(7)).toBe("");
    expect(readPreferredCompany(undefined)).toBe("");
  });
});

describe("empresa da conta nova (reunião de 04/12/2026)", () => {
  const companies = [
    { id: 1, name: "IHEA" },
    { id: 2, name: "Pesquise+" },
    { id: 3, name: "MC" },
  ];

  it("vem a do filtro da tela; sem filtro, a Pesquise+", () => {
    expect(defaultCompanyId(companies, "3")).toBe("3");
    expect(defaultCompanyId(companies, "")).toBe("2");
    // filtro com mais de uma empresa: a Pesquise+, se for uma delas; senão a pessoa escolhe
    expect(defaultCompanyId(companies, "1,2")).toBe("2");
    expect(defaultCompanyId(companies, "1,3")).toBe("");
    // filtro com uma empresa que não existe mais: como sem filtro
    expect(defaultCompanyId(companies, "99")).toBe("2");
  });

  it("só entre as empresas que a pessoa vê", () => {
    expect(defaultCompanyId(companies, "", [1, 3])).toBe("");
    expect(defaultCompanyId(companies, "3", [1, 3])).toBe("3");
    expect(defaultCompanyId(companies, "2", [1])).toBe("1"); // vê uma só: é ela
    expect(defaultCompanyId(companies, "", null)).toBe("2");
  });

  it("acha a Pesquise+ pelo nome, sem acento nem maiúscula", () => {
    expect(defaultCompanyId([{ id: 9, name: "PESQUISE MAIS LTDA" }, { id: 4, name: "MC" }], "")).toBe("9");
    expect(defaultCompanyId([{ id: 4, name: "MC" }, { id: 5, name: "IHEA" }], "")).toBe("");
  });

  it("as unidades da empresa preferida vêm primeiro, cada grupo na ordem de antes", () => {
    const units = [
      { id: 10, companyId: 1 },
      { id: 11, companyId: 2 },
      { id: 12, companyId: 1 },
      { id: 13, companyId: 2 },
    ];
    expect(unitsOfCompanyFirst(units, "2").map((unit) => unit.id)).toEqual([11, 13, 10, 12]);
    expect(unitsOfCompanyFirst(units, "").map((unit) => unit.id)).toEqual([10, 11, 12, 13]);
  });
});
