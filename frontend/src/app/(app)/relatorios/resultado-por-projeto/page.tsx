"use client";

import { FileSpreadsheet, Scale } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { DateInput } from "@/components/DateInput";
import { CARD, ErrorBox, Field, MONEY_COL, NUM, PageHeader, TD } from "@/components/finance";
import { SortHead, useSort } from "@/components/RecordParts";
import { SavedFilters } from "@/components/SavedFilters";
import { SearchSelect } from "@/components/SearchSelect";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableFooter, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError, getReference } from "@/lib/api";
import { todayInSaoPaulo } from "@/lib/cashFlow";
import { saveBlob } from "@/lib/documents";
import { yearToDate } from "@/lib/dre";
import { brl, type Reference } from "@/lib/payables";
import {
  RESULTS,
  exportProjectResult,
  getProjectResult,
  marginText,
  type ProjectResultQuery,
  type ProjectResultReport,
  type ProjectResultRow,
  type ProjectResultTotal,
} from "@/lib/projectResult";
import { arrange, type SortValue } from "@/lib/sort";
import { cn } from "@/lib/utils";

type Column = "projeto" | "empresa" | "unidade" | "cliente" | "receita" | "custo" | "resultado" | "margem";

function sortValue(row: ProjectResultRow, column: Column): SortValue {
  if (column === "projeto") return `${row.code} ${row.title}`;
  if (column === "empresa") return row.company;
  if (column === "unidade") return row.unit;
  if (column === "cliente") return row.customer;
  if (column === "receita") return Number(row.revenue);
  if (column === "custo") return Number(row.cost);
  if (column === "resultado") return Number(row.result);
  return row.margin === null ? null : Number(row.margin);
}

function Values({ row, strong }: { row: ProjectResultTotal; strong?: boolean }) {
  const negative = Number(row.result) < 0 && "text-[#b91c1c]";
  return (
    <>
      <TableCell className={cn(TD, NUM, strong && "font-semibold")}>{brl(row.revenue)}</TableCell>
      <TableCell className={cn(TD, NUM, strong && "font-semibold")}>{brl(row.cost)}</TableCell>
      <TableCell className={cn(TD, NUM, "font-semibold", negative)}>{brl(row.result)}</TableCell>
      <TableCell className={cn(TD, NUM, strong && "font-semibold", negative)}>{marginText(row.margin)}</TableCell>
    </>
  );
}

export default function ProjectResultPage() {
  const [query, setQuery] = useState<ProjectResultQuery>(() => ({
    ...yearToDate(todayInSaoPaulo()),
    company: "",
    unit: "",
    customer: "",
    result: "",
  }));
  const [reference, setReference] = useState<Reference | null>(null);
  const [data, setData] = useState<ProjectResultReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [sort, changeSort] = useSort<Column>();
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
      const result = await getProjectResult(query);
      if (mine === latest.current) setData(result);
    } catch (err) {
      if (mine !== latest.current) return;
      setData(null);
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar o resultado por projeto");
    }
  }, [query]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da tela quando o filtro muda
    void load();
  }, [load]);

  function set(key: keyof ProjectResultQuery, value: string) {
    setQuery((current) => ({
      ...current,
      [key]: value,
      // a unidade é de uma empresa: trocar a empresa limpa a unidade
      ...(key === "company" ? { unit: "" } : {}),
    }));
  }

  async function handleExport() {
    setExporting(true);
    try {
      saveBlob(await exportProjectResult(query), `resultado-por-projeto-${query.start}-a-${query.end}.xlsx`);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Não foi possível exportar o resultado por projeto");
    } finally {
      setExporting(false);
    }
  }

  const units = (reference?.units ?? []).filter((unit) => !query.company || String(unit.companyId) === query.company);
  const { company, unit, customer, result } = query;

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      <PageHeader
        section="Relatórios"
        title="Resultado por projeto"
        icon={Scale}
        subtitle="Receita, custo, resultado e margem de cada projeto, por competência, pelo valor líquido das contas (o mesmo do Relatório do projeto). A conta dividida entre projetos entra em cada um com a parte dele; provisões, contas canceladas e o que fica fora do resultado do DRE não entram."
        actions={
          <>
            <SavedFilters
              screen="resultado-projeto"
              value={{ company, unit, customer, result }}
              onApply={(saved) =>
                setQuery((current) => ({
                  ...current,
                  ...saved,
                  result: RESULTS.some((option) => option.id === saved.result) ? saved.result : "",
                }))
              }
            />
            <Button variant="outline" onClick={handleExport} disabled={exporting || !data}>
              <FileSpreadsheet aria-hidden="true" />
              {exporting ? "Exportando…" : "Exportar Excel"}
            </Button>
          </>
        }
      />

      <div data-tour="filtros" className={cn(CARD, "mb-4 flex flex-wrap items-end gap-3 px-4 py-4")}>
        <Field label="De" id="resultado-de">
          <DateInput id="resultado-de" value={query.start} onChange={(event) => set("start", event.target.value)} />
        </Field>
        <Field label="Até" id="resultado-ate">
          <DateInput id="resultado-ate" value={query.end} onChange={(event) => set("end", event.target.value)} />
        </Field>
        <Field label="Empresa" id="resultado-empresa">
          <SearchSelect
            id="resultado-empresa"
            className="w-[180px]"
            value={query.company}
            onChange={(value) => set("company", value)}
            placeholder="Todas"
            options={[{ id: "", label: "Todas" }, ...(reference?.companies ?? []).map((c) => ({ id: c.id, label: c.name }))]}
          />
        </Field>
        <Field label="Unidade" id="resultado-unidade">
          <SearchSelect
            id="resultado-unidade"
            className="w-[180px]"
            value={query.unit}
            onChange={(value) => set("unit", value)}
            placeholder="Todas"
            options={[{ id: "", label: "Todas" }, ...units.map((u) => ({ id: u.id, label: u.name }))]}
          />
        </Field>
        <Field label="Cliente" id="resultado-cliente">
          <SearchSelect
            id="resultado-cliente"
            className="w-[200px]"
            value={query.customer}
            onChange={(value) => set("customer", value)}
            placeholder="Todos"
            options={[
              { id: "", label: "Todos" },
              ...(reference?.customers ?? []).map((c) => ({ id: c.id, label: c.nickname })),
            ]}
          />
        </Field>
        <Field label="Resultado" id="resultado-sinal">
          <SearchSelect
            id="resultado-sinal"
            className="w-[160px]"
            value={query.result}
            onChange={(value) => set("result", value)}
            placeholder="Todos"
            options={RESULTS.map((option) => ({ id: option.id, label: option.label }))}
          />
        </Field>
      </div>

      {error && <ErrorBox message={error} onRetry={load} />}
      {!data && !error && (
        <div className="flex justify-center p-8">
          <Spinner aria-label="Carregando o resultado por projeto" className="size-6 text-brand-cinza-escuro/70" />
        </div>
      )}

      {data && !data.rows.length && (
        <div className={cn(CARD, "px-5 py-8 text-center text-sm text-muted-foreground")}>
          Nenhum projeto com receita ou custo nesse período e nesse filtro.
        </div>
      )}

      {data && data.rows.length > 0 && (
        <div data-tour="quadro" className={cn(CARD, "overflow-x-auto")}>
          <Table>
            <TableHeader>
              <TableRow>
                <SortHead label="Projeto" column="projeto" sort={sort} onSort={changeSort} />
                <SortHead label="Empresa" column="empresa" sort={sort} onSort={changeSort} />
                <SortHead label="Unidade" column="unidade" sort={sort} onSort={changeSort} />
                <SortHead label="Cliente" column="cliente" sort={sort} onSort={changeSort} />
                <SortHead label="Receita" column="receita" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
                <SortHead label="Custo" column="custo" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
                <SortHead label="Resultado" column="resultado" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
                <SortHead label="Margem" column="margem" sort={sort} onSort={changeSort} numeric />
              </TableRow>
            </TableHeader>
            <TableBody>
              {arrange(data.rows, sort, sortValue).map((row) => (
                <TableRow key={row.projectId}>
                  <TableCell className={cn(TD, "font-medium text-brand-cinza-escuro")}>
                    PRJ-{row.code} · {row.title}
                  </TableCell>
                  <TableCell className={TD}>{row.company ?? "—"}</TableCell>
                  <TableCell className={TD}>{row.unit ?? "—"}</TableCell>
                  <TableCell className={TD}>{row.customer ?? "—"}</TableCell>
                  <Values row={row} />
                </TableRow>
              ))}
            </TableBody>
            <TableFooter>
              <TableRow>
                <TableCell colSpan={4} className={cn(TD, "font-semibold uppercase text-brand-cinza-escuro")}>
                  Total
                </TableCell>
                <Values row={data.total} strong />
              </TableRow>
            </TableFooter>
          </Table>
        </div>
      )}
    </main>
  );
}
