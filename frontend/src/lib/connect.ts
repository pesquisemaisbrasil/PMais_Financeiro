/**
 * Projetos do P+ Connect em Cadastros (fase 6 da integração, parte 1; ADR 0031). O projeto do Connect entra
 * sem empresa (04/12): a unidade escolhida aqui, ao completar o cadastro, dá a empresa.
 */
import { send } from "./api";

/** O que "Atualizar do Connect" fez: só números (o servidor não manda nome nem chave). */
export interface ProjectSync {
  read: number;
  created: number;
  updated: number;
  clashes: number;
  mirror: number;
}

export function syncConnectProjects(): Promise<ProjectSync> {
  return send<ProjectSync>("/finance/connect/projects/sync", "POST", {});
}

/** A frase do aviso depois de "Atualizar do Connect", com o que ficou de fora e por quê. */
/** Número com separador de milhar (1.400), como a equipe lê. */
const count = (value: number, one: string, many: string) =>
  `${value.toLocaleString("pt-BR")} ${value === 1 ? one : many}`;

export function projectSyncMessage(sync: ProjectSync): { text: string; warn: boolean } {
  const done: string[] = [];
  if (sync.created) done.push(`${count(sync.created, "projeto entrou", "projetos entraram")} em Cadastros`);
  if (sync.updated) done.push(`${count(sync.updated, "projeto atualizado", "projetos atualizados")}`);
  const left: string[] = [];
  if (sync.clashes) {
    left.push(
      `${count(sync.clashes, "projeto", "projetos")} com o mesmo número de um projeto daqui (esse não é alterado)`
    );
  }
  const head = done.length ? `${done.join(" e ")}.` : `Nenhum projeto novo do Connect (${count(sync.read, "lido", "lidos")}).`;
  return { text: left.length ? `${head} Ficaram de fora: ${left.join("; ")}.` : head, warn: left.length > 0 };
}

/** O que veio do P+ Connect no projeto: só leitura no Financeiro (ADR 0031, 02/12). */
export interface ConnectProjectInfo {
  projectId: number;
  code?: string | null;
  roc?: string | null;
  status?: string | null;
  clientCode?: string | null;
  clientName?: string | null;
  startDate?: string | null;
  finishDate?: string | null;
  paymentTermDays?: number | null;
  valuePerInterview?: string | null;
  budget?: string | null;
  syncedAt?: string | null;
}

type ProjectLike = {
  connect?: ConnectProjectInfo | null;
  unitId?: number | null;
  customerId?: number | null;
  costCenterId?: number | null;
};

/** O projeto do Connect chega com o que tem lá; cliente, unidade e centro de custo se completam aqui. */
export function needsCompletion(project: ProjectLike): boolean {
  return Boolean(project.connect) && (!project.unitId || !project.customerId || !project.costCenterId);
}

/**
 * O do Connect sem empresa aparece para todos, mas só quem vê todas as empresas o completa: a unidade escolhida dá a
 * empresa (04/12, Q82). O servidor recusa do mesmo jeito.
 */
export function canEditProject(project: { connect?: unknown; companyId?: number | null }, everyCompany: boolean): boolean {
  return !project.connect || Boolean(project.companyId) || everyCompany;
}

// Só a origem (02/12): o "completar cadastro" saiu do filtro a pedido do Bruno e fica só na etiqueta da linha
export const ORIGIN_FILTERS = [
  { id: "todas", label: "Todas as origens" },
  { id: "connect", label: "Do Connect" },
  { id: "financeiro", label: "Do Financeiro" },
] as const;

export type OriginFilter = (typeof ORIGIN_FILTERS)[number]["id"];

export function matchesOrigin(fromConnect: boolean, origin: string): boolean {
  if (origin === "connect") return fromConnect;
  if (origin === "financeiro") return !fromConnect;
  return true;
}

/** A situação do projeto no Connect, como a equipe fala. */
export function connectStatusLabel(status: string | null | undefined): string {
  if (status === "active") return "Em andamento";
  if (status === "finished") return "Finalizado";
  return status ? "Outra situação no Connect" : "—";
}
