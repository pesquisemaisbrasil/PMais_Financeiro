import { describe, expect, it } from "vitest";
import { screenAllowed } from "./access";
import {
  approvalSummary,
  daySortValue,
  documentLabel,
  filterReviews,
  groupByDay,
  groupByProject,
  personName,
  personSortValue,
  projectOptions,
  projectSortValue,
  reviewKey,
  reviewSortValue,
  type ReviewPerson,
  type ReviewSummary,
} from "./connect-review";

const row: ReviewSummary = {
  connectProjectId: 1810,
  dueOn: "2030-07-15",
  projectId: 7,
  projectCode: "1810",
  projectTitle: "Pesquisa da conferência",
  companyName: "PPlus",
  description: "Entrevistadores do Connect · 1810 Pesquisa da conferência",
  people: 2,
  interviews: 3,
  advances: 0,
  amount: "174.50",
  pendingAmount: "64.30",
  pendingItems: 1,
  situation: "mudou",
  firstLaunchedOn: "2026-12-02",
  lastChangeAt: "2026-12-02T12:00:00Z",
  payableId: 40,
  blocked: null,
};

const person: ReviewPerson = {
  interviewerId: 87,
  name: "Maria Exemplo",
  interviews: 2,
  interviewsAmount: "110.20",
  advanceAmount: "0.00",
  amount: "110.20",
  document: "NF",
  invoice: "Pendente",
  situation: "aprovada",
};

describe("conferência do Connect", () => {
  it("cada lançamento é o projeto do Connect e a data de pagamento", () => {
    expect(reviewKey(row)).toBe("1810:2030-07-15");
  });

  it("sem o Connect, a pessoa aparece pelo número", () => {
    expect(personName(person)).toBe("Maria Exemplo");
    expect(personName({ ...person, name: null })).toBe("Entrevistador nº 87");
  });

  it("a nota aparece como na conta, e some sem o Connect", () => {
    expect(documentLabel(person)).toBe("NF pendente");
    expect(documentLabel({ ...person, invoice: "Recebida" })).toBe("NF recebida");
    expect(documentLabel({ ...person, document: "RPA", invoice: null })).toBe("RPA");
    expect(documentLabel({ ...person, document: null, invoice: null })).toBe("—");
  });

  it("a confirmação diz quantas pessoas, quantas entrevistas e quanto", () => {
    const fresh = { ...row, situation: "nova" as const, pendingAmount: row.amount };
    expect(approvalSummary(fresh)).toMatch(/^2 pessoas, 3 entrevistas, R\$\s?174,50$/);
    expect(approvalSummary({ ...fresh, people: 1, interviews: 1 })).toMatch(/^1 pessoa, 1 entrevista, /);
    expect(approvalSummary({ ...fresh, advances: 1 })).toMatch(/^2 pessoas, 3 entrevistas, 1 adiantamento, /);
  });

  it("no lançamento que mudou, a confirmação separa o que se aprova agora do total", () => {
    expect(approvalSummary(row)).toMatch(/^2 pessoas, 3 entrevistas, R\$\s?64,30 a aprovar de R\$\s?174,50 do lançamento$/);
  });

  it("ordena pelos números e pelo nome que a pessoa vê", () => {
    expect(reviewSortValue(row, "pending")).toBe(64.3);
    expect(reviewSortValue(row, "project")).toBe("1810 Pesquisa da conferência");
    expect(reviewSortValue(row, "description")).toBe("Entrevistadores do Connect · 1810 Pesquisa da conferência");
    expect(reviewSortValue(row, "situation")).toBe("Mudou");
    expect(personSortValue(person, "amount")).toBe(110.2);
    expect(personSortValue({ ...person, name: null }, "name")).toBe("Entrevistador nº 87");
    expect(personSortValue(person, "document")).toBe("NF pendente");
  });

  it("junta os lançamentos por projeto, somando em centavos (pedido de 09/12)", () => {
    const other = { ...row, connectProjectId: 3, projectCode: "3", projectTitle: "Hábitos de consumo", payableId: null };
    const projects = groupByProject([
      { ...other, dueOn: "2026-06-09", amount: "0.10", pendingAmount: "0.10", situation: "nova", interviews: 1 },
      row,
      { ...other, dueOn: "2026-06-08", amount: "0.20", pendingAmount: "0.20", situation: "nova", interviews: 2, advances: 1 },
      { ...other, dueOn: "2026-06-10", amount: "185.10", pendingAmount: "50.00", blocked: "O mês está fechado." },
    ]);
    // na ordem em que o primeiro lançamento de cada projeto chegou
    expect(projects.map((project) => project.projectCode)).toEqual(["3", "1810"]);
    const [consumo, conferencia] = projects;
    expect(consumo.launches.map((launch) => launch.dueOn)).toEqual(["2026-06-09", "2026-06-08", "2026-06-10"]);
    // 0,10 + 0,20 em número daria 0,30000000000000004
    expect(consumo.amount).toBe("185.40");
    expect(consumo.pendingAmount).toBe("50.30");
    expect([consumo.firstDueOn, consumo.lastDueOn]).toEqual(["2026-06-08", "2026-06-10"]);
    expect([consumo.interviews, consumo.advances]).toEqual([6, 1]);
    expect([consumo.fresh, consumo.changed, consumo.blocked]).toEqual([2, 1, 1]);
    expect([conferencia.amount, conferencia.firstDueOn, conferencia.lastDueOn]).toEqual(["174.50", "2030-07-15", "2030-07-15"]);
    expect(groupByProject([])).toEqual([]);
  });

  it("ordena os projetos pelo que a tela mostra", () => {
    const [consumo] = groupByProject([
      { ...row, connectProjectId: 3, projectCode: "3", projectTitle: "Hábitos", dueOn: "2026-06-08", blocked: "x" },
      { ...row, connectProjectId: 3, projectCode: "3", projectTitle: "Hábitos", dueOn: "2026-06-09" },
    ]);
    expect(projectSortValue(consumo, "project")).toBe("3 Hábitos");
    expect(projectSortValue(consumo, "launches")).toBe(2);
    expect(projectSortValue(consumo, "dueOn")).toBe("2026-06-08");
    expect(projectSortValue(consumo, "interviews")).toBe(6);
    expect(projectSortValue(consumo, "pending")).toBe(128.6);
    expect(projectSortValue(consumo, "amount")).toBe(349);
    // o que não dá para aprovar vem antes do que só mudou
    expect(projectSortValue(consumo, "situation")).toBe(1_000_002);
  });

  it("filtra por projeto e pelo período do pagamento", () => {
    const rows: ReviewSummary[] = [
      { ...row, connectProjectId: 3, projectCode: "3", dueOn: "2026-06-08" },
      { ...row, connectProjectId: 3, projectCode: "3", dueOn: "2026-06-10" },
      { ...row, connectProjectId: 1, projectCode: "1", dueOn: "2026-06-09" },
    ];
    const due = (found: ReviewSummary[]) => found.map((r) => `${r.projectCode}:${r.dueOn}`);
    const NO_FILTERS = { projects: "", start: null, end: null };
    expect(filterReviews(rows, NO_FILTERS)).toEqual(rows);
    expect(due(filterReviews(rows, { ...NO_FILTERS, projects: "3" }))).toEqual(["3:2026-06-08", "3:2026-06-10"]);
    expect(due(filterReviews(rows, { ...NO_FILTERS, projects: "3,1" }))).toHaveLength(3);
    // as pontas do período entram
    expect(due(filterReviews(rows, { projects: "", start: "2026-06-09", end: "2026-06-10" }))).toEqual([
      "3:2026-06-10",
      "1:2026-06-09",
    ]);
    expect(due(filterReviews(rows, { projects: "1", start: "2026-06-10", end: "2026-06-10" }))).toEqual([]);
  });

  it("o filtro mostra cada projeto uma vez, pelo código e nome", () => {
    expect(
      projectOptions([
        { ...row, connectProjectId: 10, projectCode: "10", projectTitle: "Dez" },
        { ...row, connectProjectId: 3, projectCode: "3", projectTitle: "Três" },
        { ...row, connectProjectId: 10, projectCode: "10", projectTitle: "Dez", dueOn: "2030-07-16" },
      ])
    ).toEqual([
      { id: "3", label: "3 Três" },
      { id: "10", label: "10 Dez" },
    ]);
  });

  it("junta os lançamentos por dia de pagamento, do mais próximo ao mais longe (pedido de 09/12)", () => {
    const days = groupByDay([
      { ...row, connectProjectId: 3, dueOn: "2026-06-10", amount: "0.10", pendingAmount: "0.10", people: 2 },
      { ...row, connectProjectId: 1, dueOn: "2026-06-08", situation: "nova", blocked: "O mês está fechado." },
      { ...row, connectProjectId: 1, dueOn: "2026-06-10", amount: "0.20", pendingAmount: "0.20", people: 3, advances: 1 },
    ]);
    expect(days.map((day) => [day.dueOn, day.launches.length])).toEqual([
      ["2026-06-08", 1],
      ["2026-06-10", 2],
    ]);
    const [first, second] = days;
    expect([second.amount, second.pendingAmount, second.people, second.interviews, second.advances]).toEqual([
      "0.30",
      "0.30",
      5,
      6,
      1,
    ]);
    expect([first.fresh, first.changed, first.blocked]).toEqual([1, 0, 1]);
    expect([second.fresh, second.changed, second.blocked]).toEqual([0, 2, 0]);
    expect(daySortValue(second, "dueOn")).toBe("2026-06-10");
    expect(daySortValue(second, "launches")).toBe(2);
    expect(daySortValue(second, "people")).toBe(5);
    expect(daySortValue(second, "interviews")).toBe(6);
    expect(daySortValue(second, "pending")).toBe(0.3);
    expect(daySortValue(second, "amount")).toBe(0.3);
    expect(daySortValue(first, "situation")).toBe(1_000_000);
  });

  it("some do menu para quem tem a tela bloqueada ou vê só algumas empresas", () => {
    expect(screenAllowed({ blockedScreens: [], companyIds: null }, "/conferencia-connect")).toBe(true);
    expect(screenAllowed({ blockedScreens: ["conferencia-connect"], companyIds: null }, "/conferencia-connect")).toBe(false);
    expect(screenAllowed({ blockedScreens: [], companyIds: [1] }, "/conferencia-connect")).toBe(false);
  });
});
