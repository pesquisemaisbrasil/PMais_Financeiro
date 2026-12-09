import { request, send } from "./api";
import { choiceIds } from "./choices";
import { brl, plural } from "./payables";
import type { SortValue } from "./sort";

/**
 * Conferência do Connect (reunião com o financeiro de 03/12): os lançamentos da folha do P+ Connect
 * esperando aprovação. Tipos iguais aos do backend (schemas/connect_review.py). Os nomes das pessoas e
 * da supervisão vêm do Connect na hora e não ficam guardados.
 */

export interface ReviewSummary {
  connectProjectId: number;
  dueOn: string;
  projectId: number;
  projectCode: string;
  projectTitle: string;
  companyName: string | null;
  /** A descrição da conta em Contas a pagar ("Entrevistadores do Connect · 1810 ..."). */
  description: string;
  people: number;
  interviews: number;
  advances: number;
  amount: string;
  pendingAmount: string;
  pendingItems: number;
  /** nova: nada está em Contas a pagar; mudou: parte já foi aprovada e algo mudou no Connect. */
  situation: "nova" | "mudou";
  firstLaunchedOn: string;
  lastChangeAt: string;
  payableId: number | null;
  /** Por que a aprovação não chegaria à conta (baixa feita, mês fechado). */
  blocked: string | null;
}

export interface ReviewList {
  /** false: a folha do Connect ainda não está ligada. */
  ready: boolean;
  items: ReviewSummary[];
}

export interface ReviewPerson {
  interviewerId: number;
  name: string | null;
  interviews: number;
  interviewsAmount: string;
  advanceAmount: string;
  amount: string;
  document: string | null;
  invoice: string | null;
  situation: "nova" | "mudou" | "aprovada";
}

export interface Supervision {
  coordinator: string | null;
  supervisors: { name: string; responsible: boolean }[];
}

/** Como o lançamento entra (ou já está) em Contas a pagar. */
export interface ReviewAccount {
  description: string;
  /** null: o plano de contas ou a forma da folha não estão cadastrados. */
  category: string | null;
  paymentMethod: string | null;
  unit: string | null;
  costCenter: string | null;
  /** AAAA-MM */
  competence: string;
}

export interface ReviewDetail extends ReviewSummary {
  account: ReviewAccount;
  fingerprint: string;
  heldAdvances: number;
  peopleLines: ReviewPerson[];
  /** Os nomes e as notas chegaram do Connect: sem eles, nada é aprovado. */
  connectAvailable: boolean;
  /** A equipe do projeto chegou do Connect (só para saber com quem falar). */
  teamAvailable: boolean;
  supervision: Supervision | null;
}

export interface ApproveResult {
  payableId: number;
  amount: string;
  people: number;
  dueOn: string;
}

export const REVIEW_PATH = "/conferencia-connect";

export function listReviews(): Promise<ReviewList> {
  return request<ReviewList>("/connect-review");
}

export function getReview(connectProjectId: number, dueOn: string): Promise<ReviewDetail> {
  return request<ReviewDetail>(`/connect-review/${connectProjectId}/${dueOn}`);
}

export function approveReview(connectProjectId: number, dueOn: string, fingerprint: string): Promise<ApproveResult> {
  return send<ApproveResult>(`/connect-review/${connectProjectId}/${dueOn}/approve`, "POST", { fingerprint });
}

/** A chave de um lançamento na lista: projeto do Connect × data de pagamento. */
export function reviewKey(row: Pick<ReviewSummary, "connectProjectId" | "dueOn">): string {
  return `${row.connectProjectId}:${row.dueOn}`;
}

export const SITUATION_LABELS: Record<ReviewPerson["situation"], string> = {
  nova: "Nova",
  mudou: "Mudou",
  aprovada: "Aprovada",
};

/** Quem é: o nome do Connect ou, sem ele (Connect fora do ar), o número da pessoa. */
export function personName(person: Pick<ReviewPerson, "interviewerId" | "name">): string {
  return person.name ?? `Entrevistador nº ${person.interviewerId}`;
}

/** A nota como a conta mostra: "NF recebida", "NF pendente", "RPA", "Sem NF"; sem o Connect, travessão. */
export function documentLabel(person: Pick<ReviewPerson, "document" | "invoice">): string {
  if (!person.document) return "—";
  if (person.document === "NF" && person.invoice) return `NF ${person.invoice.toLowerCase()}`;
  return person.document;
}

/**
 * O resumo do que se aprova, para a confirmação: pessoas, entrevistas (e adiantamentos) e o valor. No
 * lançamento que mudou depois de aprovado, quanto se aprova agora e de quanto é o lançamento.
 */
export function approvalSummary(
  row: Pick<ReviewSummary, "people" | "interviews" | "advances" | "amount" | "pendingAmount" | "situation">
): string {
  const parts = [plural(row.people, "pessoa", "pessoas"), plural(row.interviews, "entrevista", "entrevistas")];
  if (row.advances > 0) parts.push(plural(row.advances, "adiantamento", "adiantamentos"));
  const amount =
    row.situation === "mudou" && Number(row.pendingAmount) !== Number(row.amount)
      ? `${brl(row.pendingAmount)} a aprovar de ${brl(row.amount)} do lançamento`
      : brl(row.amount);
  return `${parts.join(", ")}, ${amount}`;
}

export type ReviewColumn =
  | "project"
  | "description"
  | "dueOn"
  | "people"
  | "interviews"
  | "situation"
  | "pending"
  | "amount";

export function reviewSortValue(row: ReviewSummary, column: ReviewColumn): SortValue {
  if (column === "project") return `${row.projectCode} ${row.projectTitle}`;
  if (column === "description") return row.description;
  if (column === "dueOn") return row.dueOn;
  if (column === "people") return row.people;
  if (column === "interviews") return row.interviews;
  if (column === "situation") return SITUATION_LABELS[row.situation];
  if (column === "pending") return Number(row.pendingAmount);
  return Number(row.amount);
}

/**
 * Os lançamentos de um projeto, juntos (pedido do Bruno, 09/12): com a folha diária, um projeto tem um lançamento
 * por data de pagamento, e a lista abre por projeto. Valores em reais com duas casas, somados em centavos.
 */
export interface ReviewProject {
  connectProjectId: number;
  projectCode: string;
  projectTitle: string;
  companyName: string | null;
  launches: ReviewSummary[];
  interviews: number;
  advances: number;
  amount: string;
  pendingAmount: string;
  firstDueOn: string;
  lastDueOn: string;
  /** Quantos lançamentos são novos, quantos mudaram depois de aprovados e quantos não dá para aprovar. */
  fresh: number;
  changed: number;
  blocked: number;
}

function cents(value: string): number {
  return Math.round(Number(value) * 100);
}

/** Junta os lançamentos por projeto, na ordem em que o primeiro de cada um chegou. */
export function groupByProject(rows: ReviewSummary[]): ReviewProject[] {
  const groups = new Map<number, { project: ReviewProject; amount: number; pending: number }>();
  for (const row of rows) {
    let group = groups.get(row.connectProjectId);
    if (!group) {
      group = {
        project: {
          connectProjectId: row.connectProjectId,
          projectCode: row.projectCode,
          projectTitle: row.projectTitle,
          companyName: row.companyName,
          launches: [],
          interviews: 0,
          advances: 0,
          amount: "0.00",
          pendingAmount: "0.00",
          firstDueOn: row.dueOn,
          lastDueOn: row.dueOn,
          fresh: 0,
          changed: 0,
          blocked: 0,
        },
        amount: 0,
        pending: 0,
      };
      groups.set(row.connectProjectId, group);
    }
    const { project } = group;
    project.launches.push(row);
    project.interviews += row.interviews;
    project.advances += row.advances;
    group.amount += cents(row.amount);
    group.pending += cents(row.pendingAmount);
    if (row.dueOn < project.firstDueOn) project.firstDueOn = row.dueOn;
    if (row.dueOn > project.lastDueOn) project.lastDueOn = row.dueOn;
    if (row.situation === "mudou") project.changed += 1;
    else project.fresh += 1;
    if (row.blocked) project.blocked += 1;
  }
  return [...groups.values()].map(({ project, amount, pending }) => ({
    ...project,
    amount: (amount / 100).toFixed(2),
    pendingAmount: (pending / 100).toFixed(2),
  }));
}

/** Os filtros da lista: projetos (ids do Connect, separados por vírgula; vazio = todos) e o período do pagamento. */
export interface ReviewFilters {
  projects: string;
  start: string | null;
  end: string | null;
}

export function filterReviews(rows: ReviewSummary[], filters: ReviewFilters): ReviewSummary[] {
  const projects = new Set(choiceIds(filters.projects));
  return rows.filter(
    (row) =>
      (projects.size === 0 || projects.has(String(row.connectProjectId))) &&
      (!filters.start || row.dueOn >= filters.start) &&
      (!filters.end || row.dueOn <= filters.end)
  );
}

/** Os projetos que têm lançamento esperando, para o filtro (código e nome, como na lista). */
export function projectOptions(rows: ReviewSummary[]): { id: string; label: string }[] {
  const seen = new Map<number, string>();
  for (const row of rows) seen.set(row.connectProjectId, `${row.projectCode} ${row.projectTitle}`);
  return [...seen.entries()]
    .map(([id, label]) => ({ id: String(id), label }))
    .sort((a, b) => a.label.localeCompare(b.label, "pt-BR", { numeric: true }));
}

/** Os lançamentos de uma data de pagamento, de todos os projetos (pedido do Bruno, 09/12). */
export interface ReviewDay {
  dueOn: string;
  launches: ReviewSummary[];
  /** Somas dos lançamentos: a mesma pessoa em dois projetos conta duas vezes. */
  people: number;
  interviews: number;
  advances: number;
  amount: string;
  pendingAmount: string;
  fresh: number;
  changed: number;
  blocked: number;
}

/** Junta os lançamentos por data de pagamento, da mais próxima para a mais longe. */
export function groupByDay(rows: ReviewSummary[]): ReviewDay[] {
  const days = new Map<string, { day: ReviewDay; amount: number; pending: number }>();
  for (const row of rows) {
    let group = days.get(row.dueOn);
    if (!group) {
      group = {
        day: {
          dueOn: row.dueOn,
          launches: [],
          people: 0,
          interviews: 0,
          advances: 0,
          amount: "0.00",
          pendingAmount: "0.00",
          fresh: 0,
          changed: 0,
          blocked: 0,
        },
        amount: 0,
        pending: 0,
      };
      days.set(row.dueOn, group);
    }
    const { day } = group;
    day.launches.push(row);
    day.people += row.people;
    day.interviews += row.interviews;
    day.advances += row.advances;
    group.amount += cents(row.amount);
    group.pending += cents(row.pendingAmount);
    if (row.situation === "mudou") day.changed += 1;
    else day.fresh += 1;
    if (row.blocked) day.blocked += 1;
  }
  return [...days.values()]
    .sort((a, b) => a.day.dueOn.localeCompare(b.day.dueOn))
    .map(({ day, amount, pending }) => ({
      ...day,
      amount: (amount / 100).toFixed(2),
      pendingAmount: (pending / 100).toFixed(2),
    }));
}

export type DayColumn = "dueOn" | "launches" | "people" | "interviews" | "situation" | "pending" | "amount";

export function daySortValue(day: ReviewDay, column: DayColumn): SortValue {
  if (column === "dueOn") return day.dueOn;
  if (column === "launches") return day.launches.length;
  if (column === "people") return day.people;
  if (column === "interviews") return day.interviews;
  if (column === "situation") return day.blocked * 1_000_000 + day.changed;
  if (column === "pending") return Number(day.pendingAmount);
  return Number(day.amount);
}

export type ProjectColumn = "project" | "launches" | "dueOn" | "interviews" | "situation" | "pending" | "amount";

export function projectSortValue(project: ReviewProject, column: ProjectColumn): SortValue {
  if (column === "project") return `${project.projectCode} ${project.projectTitle}`;
  if (column === "launches") return project.launches.length;
  if (column === "dueOn") return project.firstDueOn;
  if (column === "interviews") return project.interviews;
  // o que precisa de atenção primeiro: o que não dá para aprovar, depois o que mudou
  if (column === "situation") return project.blocked * 1_000_000 + project.changed;
  if (column === "pending") return Number(project.pendingAmount);
  return Number(project.amount);
}

export type PersonColumn = "name" | "interviews" | "interviewsAmount" | "advance" | "amount" | "document" | "situation";

export function personSortValue(person: ReviewPerson, column: PersonColumn): SortValue {
  if (column === "name") return personName(person);
  if (column === "interviews") return person.interviews;
  if (column === "interviewsAmount") return Number(person.interviewsAmount);
  if (column === "advance") return Number(person.advanceAmount);
  if (column === "amount") return Number(person.amount);
  if (column === "document") return documentLabel(person);
  return SITUATION_LABELS[person.situation];
}
