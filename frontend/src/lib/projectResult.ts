/**
 * Resultado por projeto (Bruno, 10/12/2026): receita, custo, resultado e margem de cada projeto, por competência e
 * pelo valor líquido das contas (Q39). O planejado espera o orçamento do Connect (Q40).
 */

import { fetchBlob, request } from "./api";

export interface ProjectResultTotal {
  revenue: string;
  cost: string;
  result: string;
  /** O resultado sobre a receita ("0.1250" = 12,5%); sem receita, null. */
  margin: string | null;
}

export interface ProjectResultRow extends ProjectResultTotal {
  projectId: number;
  code: string;
  title: string;
  company: string | null;
  unit: string | null;
  customer: string | null;
  status: string;
}

export interface ProjectResultReport {
  rows: ProjectResultRow[];
  total: ProjectResultTotal;
}

export const RESULTS = [
  { id: "", label: "Todos" },
  { id: "lucro", label: "Com lucro" },
  { id: "prejuizo", label: "Com prejuízo" },
] as const;

export interface ProjectResultQuery {
  start: string;
  end: string;
  company: string;
  unit: string;
  customer: string;
  result: string;
}

function params(query: ProjectResultQuery): string {
  return new URLSearchParams(Object.entries(query).filter(([, value]) => value)).toString();
}

export function getProjectResult(query: ProjectResultQuery): Promise<ProjectResultReport> {
  return request<ProjectResultReport>(`/reports/project-result?${params(query)}`);
}

export function exportProjectResult(query: ProjectResultQuery): Promise<Blob> {
  return fetchBlob(`/reports/project-result/export?${params(query)}`);
}

const PERCENT = new Intl.NumberFormat("pt-BR", {
  style: "percent",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

/** A margem em %, "—" sem receita. */
export function marginText(margin: string | null): string {
  return margin === null ? "—" : PERCENT.format(Number(margin));
}
