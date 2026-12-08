import { fold } from "./search";

/**
 * A empresa em que Contas a pagar e Contas a receber abrem para a pessoa, guardada no navegador (reunião de
 * 26/11/2026: as empresas não se misturam na lista, e cada pessoa abre na sua). Vazio: todas as empresas.
 */
const KEY = "financeiro:empresa-preferida:";

/**
 * A empresa que a conta nova já traz (reunião de 04/12/2026, decisão do Bruno): a do filtro da tela; sem filtro, a
 * Pesquise+, que é a preferencial do financeiro. Filtro com várias empresas: a Pesquise+, se for uma delas. Sempre
 * entre as empresas que a pessoa vê (`companyIds` nulo: vê todas), e a única, se ela vê uma só. Vazio quando nenhuma
 * serve: a pessoa escolhe.
 */
export function defaultCompanyId(
  companies: { id: number; name: string }[],
  filter: string,
  companyIds?: number[] | null
): string {
  const visible = companies.filter((company) => !companyIds || companyIds.includes(company.id));
  const ids = filter
    .split(",")
    .map((id) => id.trim())
    .filter(Boolean);
  const filtered = visible.filter((company) => ids.includes(String(company.id)));
  // o filtro com uma empresa que não existe mais (ou que a pessoa não vê) conta como sem filtro
  const candidates = filtered.length ? filtered : visible;
  const pick =
    candidates.length === 1
      ? candidates[0]
      : candidates.find((company) => fold(company.name).startsWith("pesquise"));
  return String(pick?.id ?? "");
}

/** As unidades da empresa preferida primeiro, cada grupo na ordem de antes (a empresa da conta a pagar vem da unidade). */
export function unitsOfCompanyFirst<T extends { companyId: number }>(units: T[], companyId: string): T[] {
  if (!companyId) return units;
  const mine = units.filter((unit) => String(unit.companyId) === companyId);
  return [...mine, ...units.filter((unit) => String(unit.companyId) !== companyId)];
}

export function readPreferredCompany(userId: number | undefined): string {
  if (!userId) return "";
  try {
    const saved = localStorage.getItem(KEY + userId) ?? "";
    return /^\d+$/.test(saved) ? saved : "";
  } catch {
    return "";
  }
}

export function savePreferredCompany(userId: number | undefined, company: string): void {
  if (!userId) return;
  try {
    if (company) localStorage.setItem(KEY + userId, company);
    else localStorage.removeItem(KEY + userId);
  } catch {
    // janela privada: a escolha vale só até recarregar
  }
}
