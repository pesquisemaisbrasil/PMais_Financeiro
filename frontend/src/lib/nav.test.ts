import { describe, expect, it } from "vitest";
import { NAV, groupOpen, isActive, normalizePath, place } from "./nav";

describe("a página atual do menu", () => {
  it("ignora a barra no fim do endereço: o site exportado da demonstração abre /contas-a-pagar/", () => {
    expect(normalizePath("/contas-a-pagar/")).toBe("/contas-a-pagar");
    expect(normalizePath("/contas-a-pagar")).toBe("/contas-a-pagar");
    expect(normalizePath("/")).toBe("/");
    expect(isActive("/contas-a-pagar", "/contas-a-pagar/", null)).toBe(true);
    expect(isActive("/contas-a-pagar", "/contas-a-pagar", null)).toBe(true);
    expect(isActive("/relatorios/projeto", "/relatorios/projeto/", null)).toBe(true);
  });

  it("só uma página fica marcada", () => {
    expect(isActive("/contas-a-receber", "/contas-a-pagar/", null)).toBe(false);
    expect(isActive("/", "/contas-a-pagar/", null)).toBe(false);
    expect(isActive("/", "/", null)).toBe(true);
    expect(isActive(undefined, "/contas-a-pagar", null)).toBe(false);
  });

  it("no Cadastros, quem decide é a aba do endereço, e sem ela vale a primeira", () => {
    expect(isActive("/cadastros?aba=suppliers", "/cadastros/", "suppliers")).toBe(true);
    expect(isActive("/cadastros?aba=companies", "/cadastros/", "suppliers")).toBe(false);
    expect(isActive("/cadastros?aba=companies", "/cadastros", null)).toBe(true);
    expect(isActive("/cadastros?aba=suppliers", "/cadastros", null)).toBe(false);
    expect(isActive("/cadastros?aba=suppliers", "/contas-a-pagar", "suppliers")).toBe(false);
  });

  it("o Extrato × despesas é a aba Extrato × sistema da Conferência bancária, e só ele acende nela (10/12)", () => {
    const bank = "/conferencia-bancaria";
    const statement = "/conferencia-bancaria?aba=diferenca";
    expect(isActive(statement, bank, "diferenca")).toBe(true);
    expect(isActive(bank, bank, "diferenca")).toBe(false);
    expect(isActive(statement, bank, null)).toBe(false);
    expect(isActive(bank, bank, null)).toBe(true);
    expect(isActive(bank, bank, "saldo")).toBe(true);
    expect(place(statement)).toEqual({ section: "Relatórios", title: "Extrato × despesas" });
  });
});

describe("o título da tela vem do menu", () => {
  it("diz a seção e a página: Financeiro - Contas a pagar, Cadastros - Fornecedores", () => {
    expect(place("/contas-a-pagar")).toEqual({ section: "Financeiro", title: "Contas a pagar" });
    expect(place("/cadastros?aba=suppliers")).toEqual({ section: "Cadastros", title: "Fornecedores" });
    expect(place("/cadastros?aba=categories")).toEqual({ section: "Cadastros", title: "Plano de contas" });
    // Incentivos saiu do menu em 18/11 (a tela fica engavetada, só pelo endereço)
    expect(() => place("/incentivos")).toThrow();
    // Feriados saiu do menu em 19/11; Impostos retidos entrou
    expect(() => place("/cadastros?aba=holidays")).toThrow();
    expect(place("/cadastros?aba=taxRates")).toEqual({ section: "Cadastros", title: "Impostos retidos" });
  });

  it("toda página do menu tem endereço próprio e um título", () => {
    const hrefs = NAV.flatMap((entry) => entry.children ?? []).flatMap((leaf) => (leaf.href ? [leaf.href] : []));
    expect(new Set(hrefs).size).toBe(hrefs.length);
    for (const href of hrefs) expect(place(href).title).not.toBe("");
  });

  it("endereço que não está no menu é erro do código, não um título em branco", () => {
    expect(() => place("/nao-existe")).toThrow("não está no menu");
  });
});

describe("grupo do menu", () => {
  const reports = NAV.find((entry) => entry.id === "relatorios")!;

  it("some quando a pessoa não abre nenhuma tela dele, mesmo com itens Em breve", () => {
    expect(groupOpen(reports, () => false)).toBe(false);
    const soon = { ...reports, children: [{ label: "Em breve" }, { href: "/relatorios/dre", label: "DRE" }] };
    expect(groupOpen(soon, (href) => href !== "/relatorios/dre")).toBe(false);
  });

  it("os relatórios estão todos no menu, nenhum Em breve (10/12)", () => {
    expect(reports.children?.map((leaf) => leaf.href)).toEqual([
      "/relatorios/projeto",
      "/relatorios/dre",
      "/relatorios/fluxo-de-caixa",
      "/relatorios/fluxo-mensal",
      "/relatorios/recebimentos-projetos",
      "/relatorios/resultado-por-projeto",
      "/conferencia-bancaria?aba=diferenca",
    ]);
  });

  it("aparece com uma tela liberada, e a entrada sem grupo não muda", () => {
    expect(groupOpen(reports, (href) => href === "/relatorios/dre")).toBe(true);
    expect(groupOpen(NAV.find((entry) => entry.id === "inicio")!, () => false)).toBe(true);
  });
});
