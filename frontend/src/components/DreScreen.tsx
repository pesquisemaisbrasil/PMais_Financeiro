"use client";

import { CalendarRange, ChevronDown, ChevronRight, FileSpreadsheet, Scale } from "lucide-react";
import Link from "next/link";
import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { DateInput } from "@/components/DateInput";
import { CARD, ErrorBox, Field, NUM, PageHeader, TD } from "@/components/finance";
import { SortHead, useSort } from "@/components/RecordParts";
import { SavedFilters } from "@/components/SavedFilters";
import { SearchSelect } from "@/components/SearchSelect";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError, getReference } from "@/lib/api";
import { todayInSaoPaulo } from "@/lib/cashFlow";
import { saveBlob } from "@/lib/documents";
import {
  SIGNS,
  exportDre,
  getDre,
  isEmpty,
  percentOf,
  shortMonthYear,
  yearToDate,
  type DreAccount,
  type DreBasis,
  type DreLine,
  type DreQuery,
  type DreReport,
  type DreStatement,
} from "@/lib/dre";
import { brl, type Reference } from "@/lib/payables";
import { arrange, type SortValue } from "@/lib/sort";
import { cn } from "@/lib/utils";

type Option = { id: number | string; label: string };

// a coluna da linha fica parada ao rolar os meses para o lado
const STICKY = "sticky left-0 z-10 bg-card shadow-[inset_-1px_0_0_var(--color-border)]";
// os meses: menos folga dos lados, para caber mais na tela
const CELL = "px-3";

/** O que muda entre o DRE (competência) e o fluxo mensal (mês do pagamento). */
const SCREENS = {
  competencia: {
    title: "DRE",
    screen: "dre",
    icon: Scale,
    name: "o DRE",
    file: "dre",
    subtitle:
      "Receita líquida, lucro bruto, lucro operacional e lucro líquido por mês, pela competência, com a % de cada valor sobre a receita líquida. O plano de contas diz em que linha cada grupo ou conta entra. Provisões e títulos cancelados ficam de fora.",
  },
  caixa: {
    title: "Fluxo mensal",
    screen: "fluxo-mensal",
    icon: CalendarRange,
    name: "o fluxo mensal",
    file: "fluxo-mensal",
    subtitle:
      "Entradas e saídas por mês, pela data do pagamento, com cada grupo do plano de contas e as contas dele. Contam as baixas e os recebimentos que valem, nas contas do fluxo de caixa.",
  },
} as const;

/** A opção que limpa o filtro vem primeiro. */
function withAll(all: string, options: Option[]): Option[] {
  return [{ id: "", label: all }, ...options];
}

/** Ao lado do valor, separada por " - ", a parte dele na receita líquida (`base`), quando há. */
function Share({ value, base }: { value: string; base?: string }) {
  const percent = base === undefined ? null : percentOf(value, base);
  return percent && <span className="text-xs font-normal opacity-75"> - {percent}</span>;
}

/** Os valores de uma linha. `base` é a receita líquida: com ela, cada valor mostra também a %. */
function Values({
  row,
  base,
  strong,
  className,
}: {
  row: DreAccount;
  base?: DreAccount;
  strong?: boolean;
  className?: string;
}) {
  const cell = cn(TD, NUM, CELL, "whitespace-nowrap");
  return (
    <>
      {row.values.map((value, index) => (
        <TableCell
          key={index}
          className={cn(cell, strong && "font-semibold", Number(value) < 0 && "text-[#b91c1c]", className)}
        >
          {Number(value) ? brl(value) : "—"}
          <Share value={value} base={base?.values[index]} />
        </TableCell>
      ))}
      <TableCell className={cn(cell, "font-semibold", Number(row.total) < 0 && "text-[#b91c1c]", className)}>
        {brl(row.total)}
        <Share value={row.total} base={base?.total} />
      </TableCell>
    </>
  );
}

/**
 * O que está aberto no quadro. Sem clique, as linhas aparecem abertas e os grupos seguem o botão
 * das contas; `flipped` guarda as linhas e os grupos que a pessoa abriu ou fechou, um a um.
 */
type Tree = {
  showAccounts: boolean;
  flipped: ReadonlySet<string>;
  toggle: (id: string) => void;
  /** Os grupos e as contas de uma linha na ordem da coluna escolhida (as linhas do DRE não mudam de lugar). */
  order: <T extends DreAccount>(rows: T[]) => T[];
};

/** A coluna: "linha", "total" ou o mês ("2026-03"). */
function dreValue(months: { month: string }[]) {
  return (row: DreAccount, column: string): SortValue => {
    if (column === "linha") return row.label;
    if (column === "total") return Number(row.total);
    return Number(row.values[months.findIndex((month) => month.month === column)] ?? 0);
  };
}

/** O título da coluna explica o que a ordem faz: o DRE é um demonstrativo, as linhas dele têm lugar certo. */
const ORDER_HINT = "Ordena os grupos e as contas dentro de cada linha; as linhas ficam na ordem do relatório";

/**
 * Uma linha do quadro que pode ter algo dentro (`open` com valor): o clique em qualquer ponto dela
 * abre ou fecha, e o botão no nome faz o mesmo pelo teclado.
 */
function OpenRow({
  open,
  onToggle,
  indent,
  strong,
  note,
  values,
  children,
}: {
  open?: boolean;
  onToggle: () => void;
  indent?: string;
  strong?: boolean;
  note?: string;
  values: ReactNode;
  children: ReactNode;
}) {
  const closable = open !== undefined;
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <TableRow
      className={cn(closable && "cursor-pointer has-aria-expanded:bg-transparent hover:has-aria-expanded:bg-accent/70")}
      onClick={closable ? onToggle : undefined}
    >
      <TableCell className={cn(TD, STICKY, "text-brand-cinza-escuro", strong && "font-semibold", indent)}>
        {closable ? (
          // o clique no botão chega à linha, que abre ou fecha
          <Button
            variant="ghost"
            aria-expanded={open}
            className={cn(
              // flex (e não inline-flex): a linha fica da mesma altura das outras
              "flex h-auto w-fit justify-start gap-1 p-0 text-[length:inherit] hover:bg-transparent hover:text-inherit has-[>svg]:px-0",
              strong ? "font-semibold" : "font-normal"
            )}
          >
            <Icon aria-hidden="true" className="text-muted-foreground" />
            <span>{children}</span>
          </Button>
        ) : (
          <span className="pl-5">{children}</span>
        )}
        {note && <span className="block pl-5 text-xs font-normal text-muted-foreground">{note}</span>}
      </TableCell>
      {values}
    </TableRow>
  );
}

/** Os grupos de uma linha; cada um abre as contas dele. */
function Groups({
  scope,
  groups,
  tree,
  base,
  strong,
}: {
  scope: string;
  groups: DreLine[];
  tree: Tree;
  base?: DreAccount;
  strong?: boolean;
}) {
  return tree.order(groups).map((group) => {
    const id = `${scope}/${group.label}`;
    const open = tree.showAccounts !== tree.flipped.has(id);
    return (
      <Fragment key={group.label}>
        <OpenRow
          open={open}
          onToggle={() => tree.toggle(id)}
          indent="pl-9"
          strong={strong}
          values={<Values row={group} base={base} />}
        >
          {group.label}
        </OpenRow>
        {open &&
          tree.order(group.accounts).map((account) => (
            <TableRow key={account.label}>
              <TableCell className={cn(TD, STICKY, "pl-[4.75rem] text-muted-foreground")}>{account.label}</TableCell>
              <Values row={account} base={base} className="text-muted-foreground" />
            </TableRow>
          ))}
      </Fragment>
    );
  });
}

/** A faixa de um bloco ou de um subtotal. `aligned` alinha o nome com o das linhas que abrem. */
function Band({
  label,
  row,
  base,
  aligned,
}: {
  label: string;
  row: DreAccount;
  base?: DreAccount;
  aligned?: boolean;
}) {
  return (
    <TableRow className="bg-muted hover:bg-muted">
      <TableCell className={cn(TD, STICKY, "bg-muted font-semibold uppercase text-brand-cinza-escuro")}>
        <span className={cn(aligned && "pl-5")}>{label}</span>
      </TableCell>
      <Values row={row} base={base} strong />
    </TableRow>
  );
}

/** O DRE: as linhas com o sinal, os subtotais e, à parte, o que fica fora do resultado. */
function Statement({ data, tree }: { data: DreStatement; tree: Tree }) {
  const outsideOpen = !tree.flipped.has("fora");
  // a base da %: o que está fora do resultado não tem
  const net = data.rows.find((row) => row.key === "receita_liquida");
  return (
    <>
      {data.rows.map((row) => {
        if (row.kind !== "linha") {
          return <Band key={row.key} label={`${SIGNS[row.sign]} ${row.label}`} row={row} base={net} aligned />;
        }
        // linha sem nada no período não abre
        const open = row.groups.length ? !tree.flipped.has(row.key) : undefined;
        return (
          <Fragment key={row.key}>
            <OpenRow
              open={open}
              onToggle={() => tree.toggle(row.key)}
              strong
              values={<Values row={row} base={net} strong />}
            >
              <span className="text-muted-foreground">{SIGNS[row.sign]} </span>
              {row.label}
            </OpenRow>
            {open && <Groups scope={row.key} groups={row.groups} tree={tree} base={net} />}
          </Fragment>
        );
      })}
      {data.outside && (
        <>
          <OpenRow
            open={outsideOpen}
            onToggle={() => tree.toggle("fora")}
            indent="pt-8"
            strong
            note="Não soma no resultado"
            values={<Values row={data.outside} className="pt-8" />}
          >
            {data.outside.label}
          </OpenRow>
          {outsideOpen && <Groups scope="fora" groups={data.outside.groups} tree={tree} />}
        </>
      )}
    </>
  );
}

/** O fluxo mensal: receitas, despesas e o resultado. */
function Blocks({ data, tree }: { data: DreReport; tree: Tree }) {
  return (
    <>
      {data.blocks.map((block) => (
        <Fragment key={block.kind}>
          <Band label={block.label} row={block} />
          <Groups scope={block.kind} groups={block.lines} tree={tree} strong />
        </Fragment>
      ))}
      <Band label="Resultado" row={data.result} />
    </>
  );
}

export function DreScreen({ basis }: { basis: DreBasis }) {
  const screen = SCREENS[basis];
  const [query, setQuery] = useState<DreQuery>(() => ({
    ...yearToDate(todayInSaoPaulo()),
    company: "",
    unit: "",
    project: "",
    costCenter: "",
  }));
  const [reference, setReference] = useState<Reference | null>(null);
  const [data, setData] = useState<DreStatement | DreReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAccounts, setShowAccounts] = useState(false);
  const [flipped, setFlipped] = useState<ReadonlySet<string>>(() => new Set());
  const [exporting, setExporting] = useState(false);
  const [sort, changeSort] = useSort<string>();
  // a busca mais recente: a resposta de um filtro que já mudou é descartada
  const latest = useRef(0);

  useEffect(() => {
    getReference().then(setReference, () => setReference(null));
  }, []);

  const load = useCallback(async () => {
    if (!query.start || !query.end) return;
    const mine = ++latest.current;
    setError(null);
    try {
      const result = await getDre(query, basis);
      if (mine === latest.current) setData(result);
    } catch (err) {
      if (mine !== latest.current) return;
      setData(null);
      setError(err instanceof ApiError ? err.message : `Não foi possível carregar ${screen.name}`);
    }
  }, [query, basis, screen.name]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da tela quando o filtro muda
    void load();
  }, [load]);

  function set(key: keyof DreQuery, value: string) {
    setQuery((current) => ({
      ...current,
      [key]: value,
      // a unidade é de uma empresa: trocar a empresa limpa a unidade
      ...(key === "company" ? { unit: "" } : {}),
    }));
  }

  function toggle(id: string) {
    setFlipped((current) => {
      const next = new Set(current);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }

  /** Vale para o quadro todo e desfaz o que foi aberto ou fechado uma linha por vez. */
  function showAll(shown: boolean) {
    setShowAccounts(shown);
    setFlipped(new Set());
  }

  async function handleExport() {
    setExporting(true);
    try {
      saveBlob(await exportDre(query, basis), `${screen.file}-${query.start}-a-${query.end}.xlsx`);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : `Não foi possível exportar ${screen.name}`);
    } finally {
      setExporting(false);
    }
  }

  const units = (reference?.units ?? []).filter((unit) => !query.company || String(unit.companyId) === query.company);
  const empty = data && isEmpty(data);
  const unmapped = data && "rows" in data ? data.unmapped : 0;
  const { company, unit, project, costCenter } = query;
  const value = dreValue(data?.months ?? []);
  const tree: Tree = { showAccounts, flipped, toggle, order: (rows) => arrange(rows, sort, value) };

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      <PageHeader
        section="Relatórios"
        title={screen.title}
        icon={screen.icon}
        subtitle={screen.subtitle}
        actions={
          <>
            <SavedFilters
              screen={screen.screen}
              value={{ company, unit, project, costCenter, showAccounts }}
              onApply={({ showAccounts: shown, ...filters }) => {
                setQuery((current) => ({ ...current, ...filters }));
                showAll(shown);
              }}
            />
            <Button variant="outline" onClick={handleExport} disabled={exporting || !data}>
              <FileSpreadsheet aria-hidden="true" />
              {exporting ? "Exportando…" : "Exportar Excel"}
            </Button>
          </>
        }
      />

      <div data-tour="filtros" className={cn(CARD, "mb-4 flex flex-wrap items-end gap-3 px-4 py-4")}>
        <Field label="De" id="dre-de">
          <DateInput id="dre-de" value={query.start} onChange={(event) => set("start", event.target.value)} />
        </Field>
        <Field label="Até" id="dre-ate">
          <DateInput id="dre-ate" value={query.end} onChange={(event) => set("end", event.target.value)} />
        </Field>
        <Field label="Empresa" id="dre-empresa">
          <SearchSelect
            id="dre-empresa"
            className="w-[180px]"
            value={query.company}
            onChange={(value) => set("company", value)}
            placeholder="Todas"
            options={withAll("Todas", (reference?.companies ?? []).map((c) => ({ id: c.id, label: c.name })))}
          />
        </Field>
        <Field label="Unidade" id="dre-unidade">
          <SearchSelect
            id="dre-unidade"
            className="w-[180px]"
            value={query.unit}
            onChange={(value) => set("unit", value)}
            placeholder="Todas"
            options={withAll("Todas", units.map((u) => ({ id: u.id, label: u.name })))}
          />
        </Field>
        <Field label="Projeto" id="dre-projeto">
          <SearchSelect
            id="dre-projeto"
            className="w-[200px]"
            value={query.project}
            onChange={(value) => set("project", value)}
            placeholder="Todos"
            options={withAll(
              "Todos",
              (reference?.projects ?? []).map((p) => ({ id: p.id, label: `PRJ-${p.code} · ${p.title}` }))
            )}
          />
        </Field>
        <Field label="Centro de custo" id="dre-centro">
          <SearchSelect
            id="dre-centro"
            className="w-[220px]"
            value={query.costCenter}
            onChange={(value) => set("costCenter", value)}
            placeholder="Todos"
            options={withAll("Todos", (reference?.costCenters ?? []).map((c) => ({ id: c.id, label: c.label })))}
          />
        </Field>
        <Button
          variant="outline"
          size="sm"
          aria-pressed={showAccounts}
          onClick={() => showAll(!showAccounts)}
        >
          {showAccounts ? "Esconder as contas" : "Mostrar as contas"}
        </Button>
      </div>

      {error && <ErrorBox message={error} onRetry={load} />}
      {!data && !error && (
        <div className="flex justify-center p-8">
          <Spinner aria-label={`Carregando ${screen.name}`} className="size-6 text-brand-cinza-escuro/70" />
        </div>
      )}

      {data && empty && (
        <div className={cn(CARD, "px-5 py-8 text-center text-sm text-muted-foreground")}>
          Nenhum lançamento nesse período e nesses filtros.
        </div>
      )}

      {data && !empty && unmapped > 0 && (
        <p className="mb-4 rounded-lg border border-[#f5c56b] bg-[#fef6e7] px-4 py-3 text-sm text-[#8a5200]">
          {unmapped === 1 ? "1 conta com lançamento está" : `${unmapped} contas com lançamento estão`} sem linha do DRE.
          Escolha a linha do grupo ou da conta em{" "}
          <Link href="/cadastros?aba=categories" className="font-semibold underline">
            Cadastros → Plano de contas
          </Link>
          .
        </p>
      )}

      {data && !empty && (
        <div data-tour="quadro" className={cn(CARD, "overflow-x-auto")}>
          {/* visível também pelo teclado e no toque: o title do cabeçalho só aparece com o mouse */}
          <p className="px-4 pt-3 text-xs text-muted-foreground">O clique no título: {ORDER_HINT.toLowerCase()}.</p>
          <Table>
            <TableHeader>
              <TableRow>
                <SortHead label="Linha" column="linha" sort={sort} onSort={changeSort} className={STICKY} title={ORDER_HINT} />
                {data.months.map((month) => (
                  <SortHead
                    key={month.month}
                    label={shortMonthYear(month.label)}
                    title={`${month.label}. ${ORDER_HINT}`}
                    column={month.month}
                    sort={sort}
                    onSort={changeSort}
                    numeric
                    className={CELL}
                  />
                ))}
                <SortHead label="Total" column="total" sort={sort} onSort={changeSort} numeric className={CELL} title={ORDER_HINT} />
              </TableRow>
            </TableHeader>
            <TableBody>
              {"rows" in data ? <Statement data={data} tree={tree} /> : <Blocks data={data} tree={tree} />}
            </TableBody>
          </Table>
        </div>
      )}
    </main>
  );
}
