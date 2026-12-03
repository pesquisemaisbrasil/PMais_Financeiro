/**
 * Ordenar as colunas das tabelas (02/12/2026, Bruno: "as tabelas têm que sempre ter colunas ordenadas").
 * O cabeçalho que ordena é o `SortHead` de `components/RecordParts.tsx`.
 */

export type SortState<C extends string> = { column: C; descending: boolean } | null;

export type SortValue = string | number | null | undefined;

/** Um clique ordena pela coluna, do menor para o maior; o seguinte, na mesma coluna, inverte. */
export function nextSort<C extends string>(current: SortState<C>, column: C): SortState<C> {
  return { column, descending: current?.column === column ? !current.descending : false };
}

function isEmpty(value: SortValue): boolean {
  return value === null || value === undefined || value === "";
}

/**
 * Ordena as linhas pelo valor da coluna: número como número (dinheiro chega como texto "1234.56": passe
 * `Number(...)`), data "aaaa-mm-dd" e texto pela ordem do texto, sem pesar acento nem caixa e com o
 * número dentro na ordem certa ("PRJ-2" antes de "PRJ-10"). Vazio vai sempre para o fim, e o empate
 * mantém a ordem em que as linhas vieram.
 */
export function sortRows<T>(items: T[], value: (item: T) => SortValue, descending: boolean): T[] {
  return [...items].sort((a, b) => {
    const x = value(a);
    const y = value(b);
    if (isEmpty(x) || isEmpty(y)) return isEmpty(x) === isEmpty(y) ? 0 : isEmpty(x) ? 1 : -1;
    const order =
      typeof x === "number" && typeof y === "number"
        ? x - y
        : String(x).localeCompare(String(y), "pt-BR", { numeric: true, sensitivity: "base" });
    return descending ? -order : order;
  });
}

/** A tabela na ordem escolhida, ou na ordem em que veio quando nenhuma coluna foi escolhida. */
export function arrange<T, C extends string>(
  items: T[],
  sort: SortState<C>,
  value: (item: T, column: C) => SortValue
): T[] {
  return sort ? sortRows(items, (item) => value(item, sort.column), sort.descending) : items;
}

/**
 * Tabela que se edita na própria linha: a ordem é a do clique, guardada pela chave de cada linha, e não muda
 * enquanto a pessoa digita (a linha não pula de lugar nem perde o cursor). Linha que não estava no clique vai
 * para o fim, na ordem em que veio.
 */
export function inOrder<T>(
  items: T[],
  order: readonly (string | number)[] | null,
  key: (item: T) => string | number
): T[] {
  if (!order) return items;
  const position = new Map(order.map((id, index) => [id, index]));
  const rank = (item: T) => position.get(key(item)) ?? order.length;
  return [...items].sort((a, b) => rank(a) - rank(b));
}
