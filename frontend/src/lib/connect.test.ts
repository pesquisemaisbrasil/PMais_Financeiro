import { describe, expect, it } from "vitest";
import {
  canEditProject,
  connectStatusLabel,
  matchesOrigin,
  needsCompletion,
  projectSyncMessage,
  type ProjectSync,
} from "./connect";

const none: ProjectSync = { read: 0, created: 0, updated: 0, clashes: 0, mirror: 0 };

describe("projetos do Connect em Cadastros", () => {
  it("o aviso diz o que entrou e o que ficou de fora, e por quê", () => {
    expect(projectSyncMessage({ ...none, read: 3, created: 2, updated: 1 })).toEqual({
      text: "2 projetos entraram em Cadastros e 1 projeto atualizado.",
      warn: false,
    });
    expect(projectSyncMessage({ ...none, read: 2, created: 1, clashes: 1 })).toEqual({
      text: "1 projeto entrou em Cadastros. Ficaram de fora: 1 projeto com o mesmo número de um projeto daqui (esse não é alterado).",
      warn: true,
    });
    expect(projectSyncMessage({ ...none, read: 5 })).toEqual({
      text: "Nenhum projeto novo do Connect (5 lidos).",
      warn: false,
    });
  });
});

describe("origem do projeto", () => {
  const connect = { projectId: 12 };
  const complete = { connect, unitId: 1, customerId: 2, costCenterId: 3 };
  const pending = { connect, unitId: 1, customerId: null, costCenterId: 3 };
  const local = { connect: null, unitId: null, customerId: null, costCenterId: null };

  it("o do Connect sem cliente, unidade ou centro de custo pede para completar o cadastro aqui", () => {
    expect(needsCompletion(pending)).toBe(true);
    expect(needsCompletion(complete)).toBe(false);
    expect(needsCompletion(local)).toBe(false); // o cadastrado aqui já nasce completo
  });

  it("o do Connect sem empresa só se edita por quem vê todas as empresas", () => {
    expect(canEditProject({ connect, companyId: null }, false)).toBe(false);
    expect(canEditProject({ connect, companyId: null }, true)).toBe(true);
    expect(canEditProject({ connect, companyId: 4 }, false)).toBe(true); // já tem empresa, que a pessoa vê
    expect(canEditProject({ connect: null, companyId: null }, false)).toBe(true); // o daqui sem empresa segue como era
  });

  it("o filtro separa o que veio do Connect do que é do Financeiro", () => {
    const all = [complete, pending, local];
    const by = (origin: string) => all.filter((p) => matchesOrigin(Boolean(p.connect), origin));
    expect(by("connect")).toEqual([complete, pending]);
    expect(by("financeiro")).toEqual([local]);
    expect(by("todas")).toEqual(all);
  });

  it("a situação do Connect em palavras", () => {
    expect([connectStatusLabel("active"), connectStatusLabel("finished"), connectStatusLabel(null)]).toEqual([
      "Em andamento",
      "Finalizado",
      "—",
    ]);
    // situação que o Financeiro não conhece não aparece crua, em inglês
    expect(connectStatusLabel("paused")).toBe("Outra situação no Connect");
  });
});
