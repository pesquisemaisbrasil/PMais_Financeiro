/**
 * Quantas contas cada página de Contas a pagar e Contas a receber mostra (reunião de 04/12/2026: "eu coloco para
 * mostrar tudo, para não ficar indo para o lado"). 0 = todas numa página só. A escolha fica no navegador, por tela e
 * por pessoa (o computador do financeiro é dividido).
 */
export const PAGE_SIZES = [12, 50, 100, 0] as const;
export type PageSize = (typeof PAGE_SIZES)[number];
export const DEFAULT_PAGE_SIZE: PageSize = 12;

const KEY = "financeiro:por-pagina:";

/** `all`: o nome de "todas" na tela ("Todos" para títulos). */
export function pageSizeLabel(size: PageSize, all = "Todas"): string {
  return size ? `${size} por página` : all;
}

/** Só uma das opções, escrita igual: "", " " e "0.0" não viram Todas. */
export function asPageSize(value: unknown): PageSize {
  return PAGE_SIZES.find((size) => String(size) === String(value)) ?? DEFAULT_PAGE_SIZE;
}

const keyOf = (screen: string, userId: number | undefined) => `${KEY}${screen}${userId ? `:${userId}` : ""}`;

export function readPageSize(screen: string, userId: number | undefined): PageSize {
  try {
    return asPageSize(localStorage.getItem(keyOf(screen, userId)));
  } catch {
    return DEFAULT_PAGE_SIZE;
  }
}

export function savePageSize(screen: string, userId: number | undefined, size: PageSize): void {
  try {
    localStorage.setItem(keyOf(screen, userId), String(size));
  } catch {
    // janela privada: a escolha vale só até recarregar
  }
}
