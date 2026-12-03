import { describe, expect, it } from "vitest";
import { arrange, inOrder, nextSort, sortRows } from "./sort";

describe("ordenar as colunas", () => {
  it("um clique ordena do menor para o maior, e o seguinte inverte", () => {
    const first = nextSort(null, "valor");
    expect(first).toEqual({ column: "valor", descending: false });
    expect(nextSort(first, "valor")).toEqual({ column: "valor", descending: true });
    // outra coluna recomeça do menor para o maior
    expect(nextSort({ column: "valor", descending: true }, "data")).toEqual({ column: "data", descending: false });
  });

  it("dinheiro como número, com negativo e milhar na ordem certa", () => {
    const rows = ["128800.00", "-430143.11", "4286.91", "0.00"].map((amount) => ({ amount }));
    const up = sortRows(rows, (row) => Number(row.amount), false).map((row) => row.amount);
    expect(up).toEqual(["-430143.11", "0.00", "4286.91", "128800.00"]);
    const down = sortRows(rows, (row) => Number(row.amount), true).map((row) => row.amount);
    expect(down).toEqual(["128800.00", "4286.91", "0.00", "-430143.11"]);
  });

  it("texto sem pesar acento nem caixa, com o número dentro na ordem certa", () => {
    const names = ["Banco Itaú", "banco inter", "22 · Banco Itau", "2 · Caixinha", "PRJ-10", "PRJ-2"];
    expect(sortRows(names, (name) => name, false)).toEqual([
      "2 · Caixinha",
      "22 · Banco Itau",
      "banco inter",
      "Banco Itaú",
      "PRJ-2",
      "PRJ-10",
    ]);
  });

  it("data aaaa-mm-dd pela ordem do texto, e vazio sempre no fim", () => {
    const days = ["2026-11-30", null, "2026-11-03", "", "2026-12-01"];
    expect(sortRows(days, (day) => day, false)).toEqual(["2026-11-03", "2026-11-30", "2026-12-01", null, ""]);
    expect(sortRows(days, (day) => day, true)).toEqual(["2026-12-01", "2026-11-30", "2026-11-03", null, ""]);
  });

  it("sem coluna escolhida, fica a ordem em que veio; o empate mantém a ordem", () => {
    const rows = [
      { id: 1, kind: "b" },
      { id: 2, kind: "a" },
      { id: 3, kind: "b" },
    ];
    expect(arrange(rows, null, (row) => row.kind)).toBe(rows);
    const sorted = arrange(rows, { column: "kind", descending: false }, (row) => row.kind);
    expect(sorted.map((row) => row.id)).toEqual([2, 1, 3]);
  });
});

describe("a ordem presa ao clique (tabela que se edita na linha)", () => {
  const rows = [
    { index: 1, amount: 300 },
    { index: 2, amount: 100 },
    { index: 3, amount: 200 },
  ];

  it("sem clique, a tabela fica como veio", () => {
    expect(inOrder(rows, null, (row) => row.index)).toBe(rows);
  });

  it("a ordem do clique não muda quando o valor muda depois", () => {
    const order = arrange(rows, { column: "amount", descending: false }, (row) => row.amount).map((row) => row.index);
    expect(order).toEqual([2, 3, 1]);
    // a pessoa digitou 999 na parcela 2: ela continua no mesmo lugar
    const edited = rows.map((row) => (row.index === 2 ? { ...row, amount: 999 } : row));
    expect(inOrder(edited, order, (row) => row.index).map((row) => row.index)).toEqual([2, 3, 1]);
  });

  it("linha que não estava no clique vai para o fim, na ordem em que veio", () => {
    const more = [...rows, { index: 4, amount: 50 }, { index: 5, amount: 10 }];
    expect(inOrder(more, [3, 1], (row) => row.index).map((row) => row.index)).toEqual([3, 1, 2, 4, 5]);
  });
});
