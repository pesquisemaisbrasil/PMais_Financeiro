/**
 * Os três níveis de acesso, as telas que o admin bloqueia por pessoa e as demandas (Bruno, 19/11/2026).
 * A regra que vale é a do servidor (backend/core/permissions.py); aqui só se esconde o que não abre.
 */

export const ROLE_LABELS: Record<string, string> = {
  superadmin: "Super admin",
  admin: "Admin",
  financeiro: "Usuário",
};

export const isAdmin = (role: string | undefined) => role === "admin" || role === "superadmin";
export const isSuperAdmin = (role: string | undefined) => role === "superadmin";

const SCREENS = ["contas-a-pagar", "contas-a-receber", "conferencia-connect", "conferencia-bancaria", "divergencias"];

/** A tela bloqueável de um endereço; null para as que não se bloqueiam (Início, Acessos...). */
export function screenOf(href: string): string | null {
  const path = href.split("?")[0].replace(/\/+$/, "");
  if (path === "/cadastros") return "cadastros";
  if (path === "/relatorios/projeto") return "relatorio-projeto";
  if (path === "/relatorios/fluxo-de-caixa") return "fluxo-de-caixa";
  if (path === "/relatorios/dre") return "dre";
  if (path === "/notas-e-rpa") return "notas-e-rpa";
  if (path === "/relatorios/fluxo-mensal") return "fluxo-mensal";
  if (path === "/relatorios/recebimentos-projetos") return "recebimentos-projetos";
  if (path === "/relatorios/resultado-por-projeto") return "resultado-projeto";
  return SCREENS.find((screen) => path === `/${screen}`) ?? null;
}

/** Telas que juntam todas as empresas: o servidor recusa (403) quem vê só algumas, então ela some do menu. */
const ALL_COMPANIES_SCREENS = ["conferencia-connect", "divergencias"];

export function screenAllowed(
  user: { blockedScreens?: string[]; companyIds?: number[] | null },
  href: string
): boolean {
  const screen = screenOf(href);
  if (!screen) return true;
  if (ALL_COMPANIES_SCREENS.includes(screen) && user.companyIds) return false;
  return !(user.blockedScreens ?? []).includes(screen);
}

type WithCompanies = { companyIds?: number[] | null } | null | undefined;

/** A pessoa vê todas as empresas? Só algumas some com o que junta empresas (comprovantes do Connect, empresa nova). */
export const seesEveryCompany = (user: WithCompanies) => !user?.companyIds;

/**
 * Tira do filtro de empresa as que a pessoa não vê mais (a preferida, a lembrada ou a de um favorito antigo): senão a
 * lista abriria vazia. O servidor filtra de qualquer jeito.
 */
export function keepAllowedCompanies(filters: Record<string, string>, user: WithCompanies): Record<string, string> {
  const ids = user?.companyIds;
  if (!filters.company || !ids) return filters;
  const kept = filters.company.split(",").filter((id) => ids.includes(Number(id)));
  const rest = Object.fromEntries(Object.entries(filters).filter(([key]) => key !== "company"));
  return kept.length ? { ...rest, company: kept.join(",") } : rest;
}

export const DEMAND_KINDS = [
  { id: "nova", label: "Abrir nova demanda" },
  { id: "bug", label: "Correção de bugs" },
  { id: "regra", label: "Correção de regra" },
] as const;

const IMAGE_TYPES: Record<string, string> = { "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp" };
export const DEMAND_ACCEPT = [...Object.keys(IMAGE_TYPES), "application/pdf"].join(",");
export const MAX_DEMAND_BYTES = 10 * 1024 * 1024;

/** O problema do anexo escolhido ou colado, em palavras; null quando ele serve. */
export function demandFileProblem(file: File): string | null {
  if (!DEMAND_ACCEPT.split(",").includes(file.type)) return "Anexe uma imagem (PNG, JPG ou WEBP) ou um PDF.";
  if (file.size > MAX_DEMAND_BYTES) return "O anexo passa de 10 MB. Envie um arquivo menor.";
  return null;
}

/** O print do Ctrl+V (Windows + Shift + S), se o que foi colado tem uma imagem. */
export function pastedDemandImage(data: Pick<DataTransfer, "files"> | null): File | null {
  const file = [...(data?.files ?? [])].find((item) => item.type in IMAGE_TYPES);
  return file ? new File([file], `print-colado.${IMAGE_TYPES[file.type]}`, { type: file.type }) : null;
}

/** Iniciais da bolinha do perfil: o que está entre parênteses não conta ("Bruno (super admin)" vira "B"). */
export function initialsOf(name: string): string {
  const words = name
    .replace(/\(.*?\)/g, " ")
    .split(/\s+/)
    .filter((word) => /^\p{L}/u.test(word));
  return (
    words
      .slice(0, 2)
      .map((word) => word[0])
      .join("")
      .toUpperCase() || "?"
  );
}
