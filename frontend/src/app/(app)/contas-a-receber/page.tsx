"use client";

import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Ban,
  CalendarClock,
  CalendarDays,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Download,
  Eye,
  Hourglass,
  Plus,
  Repeat,
  Search,
  SlidersHorizontal,
  TriangleAlert,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { CompanyPicker } from "@/components/CompanyPicker";
import { PageSizePicker } from "@/components/PageSizePicker";
import { useScreenSearchParams, useTabMemoryKey } from "@/components/ScreenTabs";
import { keepAllowedCompanies } from "@/lib/access";
import { useAuth } from "@/lib/auth-context";
import { readPreferredCompany } from "@/lib/preferred-company";
import { readPageSize, savePageSize, type PageSize } from "@/lib/page-size";
import { readTabMemory, remembered, rememberedDay, rememberedFilters, writeTabMemory } from "@/lib/tabs";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { CARD, ErrorBox, NUM, PageHeader, TD, TH, Tag } from "@/components/finance";
import { IndicatorCard, type IndicatorTone } from "@/components/IndicatorCard";
import { PeriodPicker } from "@/components/PeriodPicker";
import { PrintButton } from "@/components/PrintButton";
import { SavedFilters } from "@/components/SavedFilters";
import { MultiSearchSelect } from "@/components/MultiSearchSelect";
import { SearchSelect } from "@/components/SearchSelect";
import { SeriesDialog } from "@/components/SeriesDialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError, getReference, type ExportFormat } from "@/lib/api";
import { place } from "@/lib/nav";
import {
  brl,
  formatDate,
  monthRange,
  notifyPayablesChanged,
  plural,
  revenueCategories,
  seriesLabel,
  type PeriodMode,
  type Reference,
} from "@/lib/payables";
import {
  DATE_FIELDS,
  INDICATORS,
  SITUATION_LABELS,
  daysLateText,
  exportReceivables,
  listReceivables,
  printReceivables,
  type ReceivableDateField,
  type ReceivableDetail,
  type ReceivableIndicator,
  type ReceivableList,
  type ReceivableRow,
  type ReceivableSort,
} from "@/lib/receivables";
import { cn } from "@/lib/utils";
import {
  DelinquencyDialog,
  DetailDialog,
  NewReceivableDialog,
  RECEIVABLE_SERIES_API,
  RECEIVABLE_SERIES_TEXTS,
  ReceiveDialog,
  SituationBadge,
} from "./dialogs";

const COLUMNS: { id: string; label: string; sort?: ReceivableSort; numeric?: boolean }[] = [
  { id: "vencimento", label: "Vencimento", sort: "vencimento" },
  { id: "cliente", label: "Cliente", sort: "cliente" },
  { id: "projeto", label: "Projeto", sort: "projeto" },
  { id: "categoria", label: "Conta de receita", sort: "categoria" },
  { id: "situacao", label: "Situação", sort: "situacao" },
  { id: "valor", label: "Líquido", sort: "valor", numeric: true },
  { id: "recebido", label: "Recebido", sort: "recebido", numeric: true },
  { id: "pendente", label: "Pendente", sort: "pendente", numeric: true },
];

// O ícone e a cor de cada indicador, os mesmos das etiquetas da lista.
const INDICATOR_LOOK: Record<ReceivableIndicator, { icon: LucideIcon; tone: IndicatorTone }> = {
  total: { icon: Wallet, tone: "azul" },
  recebidos: { icon: CircleCheck, tone: "verde" },
  pendentes: { icon: Hourglass, tone: "ceu" },
  vencidos: { icon: TriangleAlert, tone: "vermelho" },
  hoje: { icon: CalendarClock, tone: "ambar" },
  avencer: { icon: CalendarDays, tone: "neutro" },
  cancelados: { icon: Ban, tone: "cinza" },
};

const MODES: { id: PeriodMode; label: string }[] = [
  { id: "dia", label: "Dia" },
  { id: "semana", label: "Semana" },
  { id: "mes", label: "Mês" },
  { id: "ano", label: "Ano" },
  { id: "tudo", label: "Tudo" },
  { id: "periodo", label: "Período" },
];

const SITUATION_FILTER = (Object.keys(SITUATION_LABELS) as (keyof typeof SITUATION_LABELS)[]).map((id) => ({
  id,
  label: SITUATION_LABELS[id],
}));

function IconButton({ icon: Icon, label, onClick }: { icon: LucideIcon; label: string; onClick: () => void }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={label} onClick={onClick}>
          <Icon size={16} />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

/** Cada filtro aceita mais de uma opção: o valor é o texto dos ids separados por vírgula. */
function FilterSelect({
  label,
  value,
  options,
  onChange,
  exclusiveIds,
}: {
  label: string;
  value: string;
  options: { id: number | string; label: string }[];
  onChange: (value: string) => void;
  exclusiveIds?: string[];
}) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
      {label}
      <MultiSearchSelect
        ariaLabel={label}
        value={value}
        options={options}
        onChange={onChange}
        exclusiveIds={exclusiveIds}
        className="h-8 bg-card text-[13px] text-foreground"
      />
    </label>
  );
}

function Cell({ row, column }: { row: ReceivableRow; column: string }) {
  const numeric = cn(TD, NUM);
  switch (column) {
    case "vencimento":
      return <TableCell className={cn(TD, "whitespace-nowrap")}>{formatDate(row.dueDate)}</TableCell>;
    case "cliente":
      return (
        <TableCell className={cn(TD, "min-w-[180px] whitespace-normal")}>
          <span className="font-medium text-brand-cinza-escuro">{row.customer}</span>{" "}
          {row.series && (
            <Tag color="cinza" icon={Repeat}>
              {seriesLabel(row.series)}
            </Tag>
          )}
          <span className="block text-xs font-normal text-muted-foreground">
            {row.description}
            {row.contract && ` · contrato ${row.contract}`}
            {row.documentNumber && ` · ${row.documentType} ${row.documentNumber}`}
          </span>
        </TableCell>
      );
    case "projeto":
      return (
        <TableCell className={cn(TD, "whitespace-normal")}>
          {row.projectCode ? (
            <span className="font-semibold text-brand-azul-deep">PRJ-{row.projectCode}</span>
          ) : (
            <span className="text-muted-foreground">Sem projeto</span>
          )}
        </TableCell>
      );
    case "categoria":
      return <TableCell className={cn(TD, "whitespace-normal")}>{row.categoryName}</TableCell>;
    case "situacao":
      return (
        <TableCell className={TD}>
          <span className="flex flex-col items-start gap-1">
            <SituationBadge situation={row.situation} />
            {row.daysLate !== null && (
              <span className="text-[11px] font-semibold text-[#b91c1c]">{daysLateText(row.daysLate)}</span>
            )}
          </span>
        </TableCell>
      );
    case "valor":
      return (
        <TableCell className={numeric}>
          {brl(row.net)}
          {row.net !== row.amount && (
            <span className="block text-[11px] font-normal text-muted-foreground">
              principal {brl(row.amount)}
            </span>
          )}
        </TableCell>
      );
    case "recebido":
      return (
        <TableCell className={cn(numeric, "text-[#047857]")}>{Number(row.received) ? brl(row.received) : "—"}</TableCell>
      );
    default:
      return (
        <TableCell className={cn(numeric, "font-bold")}>{Number(row.pending) ? brl(row.pending) : "—"}</TableCell>
      );
  }
}

export default function ReceivablesPage() {
  return (
    <Suspense>
      <ReceivablesByUrl />
    </Suspense>
  );
}

/** A busca geral do topo manda `?busca=` e `?conta=`: a tela recomeça com a busca ou com a conta aberta. */
function ReceivablesByUrl() {
  const params = useScreenSearchParams();
  const linkedId = Number(params.get("conta")) || null;
  const linkedSearch = params.get("busca") ?? "";
  const linkedMode = (params.get("modo") as PeriodMode | null) ?? "dia";
  // O endereço manda (busca geral, link de uma conta). Sem ele, a aba volta como estava antes do F5 (26/11).
  const linked = [...params.keys()].some((key) => key !== "copia");
  return (
    <ReceivablesContent
      key={`${linkedId}|${linkedSearch}|${linkedMode}`}
      linkedId={linkedId}
      linkedSearch={linkedSearch}
      linkedMode={linkedMode}
      linked={linked}
    />
  );
}

/** A ordem lembrada, se a coluna ainda ordenar. */
function rememberedSort(value: unknown): { column: ReceivableSort; descending: boolean } | undefined {
  if (!value || typeof value !== "object") return undefined;
  const { column, descending } = value as { column?: unknown; descending?: unknown };
  const known = COLUMNS.find((option) => option.sort && option.sort === column)?.sort;
  return known ? { column: known, descending: descending === true } : undefined;
}

function ReceivablesContent({
  linkedId,
  linkedSearch,
  linkedMode,
  linked,
}: {
  linkedId: number | null;
  linkedSearch: string;
  linkedMode: PeriodMode;
  linked: boolean;
}) {
  const { user } = useAuth();
  const memoryKey = useTabMemoryKey();
  const [memory] = useState(() => (linked ? null : readTabMemory(memoryKey)));
  const [mode, setMode] = useState<PeriodMode>(remembered(memory?.mode, MODES) ?? linkedMode);
  const [ref, setRef] = useState<string | null>(rememberedDay(memory?.ref) ?? null);
  const [rangeStart, setRangeStart] = useState(rememberedDay(memory?.rangeStart) ?? "");
  const [rangeEnd, setRangeEnd] = useState(rememberedDay(memory?.rangeEnd) ?? "");
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [dateField, setDateField] = useState<ReceivableDateField>(
    remembered(memory?.dateField, DATE_FIELDS) ?? "vencimento"
  );
  const [indicator, setIndicator] = useState<ReceivableIndicator>(remembered(memory?.indicator, INDICATORS) ?? "total");
  // a lista abre na empresa preferida da pessoa (reunião de 26/11/2026: as empresas não se misturam)
  const [filters, setFilters] = useState<Record<string, string>>(() => {
    const saved = rememberedFilters(memory?.filters);
    if (saved) return keepAllowedCompanies(saved, user);
    const preferred = linked ? "" : readPreferredCompany(user?.id);
    return preferred ? keepAllowedCompanies({ company: preferred }, user) : {};
  });
  const savedSearch = typeof memory?.search === "string" ? memory.search : linkedSearch;
  const [searchText, setSearchText] = useState(savedSearch);
  const [search, setSearch] = useState(savedSearch);
  const [sort, setSort] = useState<{ column: ReceivableSort; descending: boolean }>(
    () => rememberedSort(memory?.sort) ?? { column: "vencimento", descending: false }
  );
  const [page, setPage] = useState(typeof memory?.page === "number" && memory.page >= 1 ? memory.page : 1);
  const [pageSize, setPageSize] = useState<PageSize>(() => readPageSize("contas-a-receber", user?.id));

  useEffect(() => {
    writeTabMemory(memoryKey, {
      mode,
      ref,
      rangeStart,
      rangeEnd,
      dateField,
      indicator,
      filters,
      search: searchText,
      sort,
      page,
    });
  }, [memoryKey, mode, ref, rangeStart, rangeEnd, dateField, indicator, filters, searchText, sort, page]);

  const [data, setData] = useState<ReceivableList | null>(null);
  const [reference, setReference] = useState<Reference | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [referenceError, setReferenceError] = useState(false);
  const lastRequest = useRef(0);

  const [creating, setCreating] = useState(false);
  const [receiving, setReceiving] = useState<ReceivableRow | null>(null);
  const [viewing, setViewing] = useState<number | null>(linkedId);
  const [delinquency, setDelinquency] = useState(false);
  const [seriesAction, setSeriesAction] = useState<{ row: ReceivableRow; mode: "edit" | "cancel" } | null>(null);
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    // Só quando o texto digitado mudou a busca: sem isso, 300 ms depois de abrir a tela ou de
    // "Limpar filtros", a lista voltava para a página 1 mesmo com a busca igual (como no a pagar).
    if (searchText === search) return;
    const timer = setTimeout(() => {
      setSearch(searchText);
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchText, search]);

  const query = useMemo(
    () => ({
      mode,
      ref,
      start: rangeStart,
      end: rangeEnd,
      dateField,
      indicator,
      filters,
      search,
      sort: sort.column,
      descending: sort.descending,
      page,
      pageSize,
    }),
    [mode, ref, rangeStart, rangeEnd, dateField, indicator, filters, search, sort, page, pageSize],
  );

  const load = useCallback(async () => {
    // Clicar rápido no período dispara vários pedidos: só vale a resposta do último.
    const request = ++lastRequest.current;
    setError(null);
    try {
      const list = await listReceivables(query);
      if (request !== lastRequest.current) return;
      // O último título da página saiu da lista: volta para a última página que ainda existe.
      if (!list.items.length && list.total > 0 && list.page > 1) {
        setPage(Math.ceil(list.total / list.pageSize));
        return;
      }
      setData(list);
    } catch (err) {
      if (request !== lastRequest.current) return;
      // Sem valores antigos na tela: eles pareceriam ser os do período novo.
      setData(null);
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar os títulos");
    }
  }, [query]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da tela quando os filtros mudam
    void load();
  }, [load]);

  const loadReference = useCallback(() => {
    setReferenceError(false);
    getReference().then(setReference, () => setReferenceError(true));
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca inicial dos cadastros
    loadReference();
  }, [loadReference]);

  const effectiveRef = ref ?? data?.today ?? "";

  function changed() {
    notifyPayablesChanged();
    void load();
  }

  function resetPageAnd(action: () => void) {
    action();
    setPage(1);
  }

  function changePageSize(next: PageSize) {
    savePageSize("contas-a-receber", user?.id, next);
    resetPageAnd(() => setPageSize(next));
  }

  function changeMode(next: PeriodMode) {
    resetPageAnd(() => {
      // O período livre começa no mês que estava à vista, e a pessoa ajusta as duas datas.
      if (next === "periodo" && !rangeStart && effectiveRef) {
        const month = monthRange(effectiveRef);
        setRangeStart(month.start);
        setRangeEnd(month.end);
      }
      setMode(next);
      if (next === "periodo") setCalendarOpen(true);
    });
  }

  function applyDates(start: string, end: string) {
    resetPageAnd(() => {
      if (start === end) {
        setMode("dia");
        setRef(start);
      } else {
        setMode("periodo");
        setRangeStart(start);
        setRangeEnd(end);
      }
    });
  }

  async function exportList(format: ExportFormat) {
    setExporting(true);
    try {
      const url = URL.createObjectURL(await exportReceivables(query, format));
      const link = document.createElement("a");
      link.href = url;
      link.download = `contas-a-receber-${data?.today ?? "lista"}.${format}`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Não foi possível exportar");
    } finally {
      setExporting(false);
    }
  }

  function changeSort(column: ReceivableSort) {
    setSort((current) => ({ column, descending: current.column === column ? !current.descending : false }));
  }

  // a empresa fica no alto da lista, não na gaveta: não conta como filtro e fica no "Limpar filtros"
  const drawerFilters =
    Object.entries(filters).filter(([key, value]) => key !== "company" && value).length +
    (dateField !== "vencimento" ? 1 : 0);
  const activeFilters = drawerFilters + (search ? 1 : 0) + (indicator !== "total" ? 1 : 0);
  const rows = data?.items ?? [];
  const pageCount = data ? Math.max(1, Math.ceil(data.total / data.pageSize)) : 1;

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      <PageHeader
        {...place("/contas-a-receber")}
        icon={Wallet}
        actions={
          <div className="flex flex-wrap gap-2">
            {reference && (
              <CompanyPicker
                companies={reference.companies}
                value={filters.company ?? ""}
                onChange={(company) => resetPageAnd(() => setFilters((f) => ({ ...f, company })))}
              />
            )}
            <Button variant="outline" onClick={() => setDelinquency(true)}>
              <TriangleAlert size={16} />
              Inadimplência
            </Button>
            <Button onClick={() => setCreating(true)} disabled={!reference}>
              <Plus size={16} />
              Nova conta a receber
            </Button>
          </div>
        }
      />

      {error && (
        <div className="mb-4">
          <ErrorBox message={error} onRetry={load} />
        </div>
      )}
      {referenceError && (
        <div className="mb-4">
          <ErrorBox
            message="Não foi possível carregar os cadastros. Sem eles, não dá para lançar nem receber."
            onRetry={loadReference}
          />
        </div>
      )}

      <div data-tour="indicadores" className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-3">
        {INDICATORS.map((option, index) => {
          const value = data?.indicators[option.id];
          const look = INDICATOR_LOOK[option.id];
          return (
            <IndicatorCard
              key={option.id}
              index={index}
              label={option.label}
              icon={look.icon}
              tone={look.tone}
              active={indicator === option.id}
              danger={option.id === "vencidos" && Boolean(value?.count)}
              value={value ? brl(value.value) : "—"}
              count={value ? plural(value.count, "título", "títulos") : "\u00a0"}
              onClick={() => resetPageAnd(() => setIndicator(option.id))}
            />
          );
        })}
      </div>

      <div className={CARD}>
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-4">
          <div data-tour="barra" className="flex flex-wrap items-center gap-2">
            {data && (
              <PeriodPicker
                label={
                  data.rangeStart && data.rangeEnd
                    ? `${formatDate(data.rangeStart)} até ${formatDate(data.rangeEnd)}`
                    : "Todo o período"
                }
                start={data.rangeStart}
                end={data.rangeEnd}
                today={data.today}
                open={calendarOpen}
                onOpenChange={setCalendarOpen}
                onApply={applyDates}
              />
            )}
            <Select value={mode} onValueChange={(next) => changeMode(next as PeriodMode)}>
              <SelectTrigger className="w-[120px] bg-card" aria-label="Visão por período">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {MODES.map((option) => (
                  <SelectItem key={option.id} value={option.id}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button
              variant="outline"
              className="h-9 gap-2 bg-card font-normal"
              aria-expanded={filtersOpen}
              onClick={() => setFiltersOpen((open) => !open)}
            >
              <SlidersHorizontal size={16} />
              Filtros
              {drawerFilters > 0 && (
                <span className="rounded-full bg-brand-azul-deep px-1.5 text-[11px] font-semibold text-white">
                  {drawerFilters}
                </span>
              )}
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" className="h-9 gap-2 bg-card font-normal" disabled={exporting}>
                  <Download size={16} />
                  {exporting ? "Exportando…" : "Exportar"}
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                <DropdownMenuItem onSelect={() => exportList("xlsx")}>Excel (.xlsx)</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => exportList("csv")}>CSV (para outros sistemas)</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <PrintButton load={() => printReceivables(query)} />
            <PageSizePicker value={pageSize} onChange={changePageSize} noun="Títulos" all="Todos" />
            <SavedFilters
              screen="contas-a-receber"
              className="h-9 gap-2 bg-card font-normal"
              value={{ filters, dateField, indicator, search: searchText, sort }}
              onApply={(saved) =>
                resetPageAnd(() => {
                  setFilters(keepAllowedCompanies(saved.filters, user));
                  setDateField(saved.dateField);
                  setIndicator(saved.indicator);
                  setSearchText(saved.search);
                  setSearch(saved.search);
                  setSort(saved.sort);
                })
              }
            />
          </div>
          <div data-tour="busca" className="relative w-full max-w-[300px]">
            <Search size={16} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-brand-cinza-escuro/40" />
            <Input
              className="bg-card pl-8"
              aria-label="Buscar título, cliente ou contrato"
              placeholder="Buscar título, cliente ou contrato…"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
            />
          </div>
        </div>

        {activeFilters > 0 && (
          <div className="flex flex-wrap items-center gap-3 border-t border-border/60 px-4 py-2.5">
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0 text-xs"
              onClick={() =>
                resetPageAnd(() => {
                  setFilters((f): Record<string, string> => (f.company ? { company: f.company } : {}));
                  setDateField("vencimento");
                  setSearchText("");
                  setSearch("");
                  setIndicator("total");
                })
              }
            >
              Limpar filtros ({activeFilters})
            </Button>
          </div>
        )}

        {!data ? (
          !error && (
            <div className="flex justify-center p-8">
              <Spinner aria-label="Carregando" className="size-6 text-brand-cinza-escuro/70" />
            </div>
          )
        ) : rows.length ? (
          <>
            <Table data-tour="lista" className="border-t border-border/60">
              <TableHeader className="[&_tr]:border-border/60">
                <TableRow>
                  {COLUMNS.map((column) => {
                    const sorted = column.sort && sort.column === column.sort;
                    return (
                      <TableHead
                        key={column.id}
                        className={cn(TH, column.numeric && NUM)}
                        aria-sort={sorted ? (sort.descending ? "descending" : "ascending") : "none"}
                      >
                        {column.sort ? (
                          <Button
                            variant="ghost"
                            size="sm"
                            // número alinha à direita: o ícone vai antes do título, que fica em cima do valor
                            className={cn(
                              "h-auto gap-1 p-0 text-xs font-medium text-muted-foreground hover:bg-transparent hover:text-brand-cinza-escuro has-[>svg]:px-0",
                              column.numeric && "flex-row-reverse"
                            )}
                            onClick={() => changeSort(column.sort as ReceivableSort)}
                          >
                            {column.label}
                            {sorted ? (
                              sort.descending ? (
                                <ArrowDown size={12} />
                              ) : (
                                <ArrowUp size={12} />
                              )
                            ) : (
                              <ArrowUpDown size={12} className="opacity-40" aria-hidden />
                            )}
                          </Button>
                        ) : (
                          column.label
                        )}
                      </TableHead>
                    );
                  })}
                  <TableHead className={cn(TH, "px-2")}>Ações</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody className="[&_tr]:border-border/50">
                {rows.map((row, index) => (
                  <TableRow
                    key={row.id}
                    // Linhas alternadas em cinza, como no Contas a pagar.
                    className={cn(index % 2 === 1 && "bg-[#f1f5f9]", "hover:bg-[#e6ecf4]")}
                  >
                    {COLUMNS.map((column) => (
                      <Cell key={column.id} row={row} column={column.id} />
                    ))}
                    <TableCell className={cn(TD, "whitespace-nowrap px-2 text-left")}>
                      <IconButton icon={Eye} label="Ver detalhes" onClick={() => setViewing(row.id)} />
                      {row.series && (
                        <IconButton
                          icon={Repeat}
                          label="Alterar ou cancelar a série"
                          onClick={() => setSeriesAction({ row, mode: "edit" })}
                        />
                      )}
                      {row.series && (
                        <IconButton
                          icon={Ban}
                          label="Cancelar os títulos da série"
                          onClick={() => setSeriesAction({ row, mode: "cancel" })}
                        />
                      )}
                      {row.canReceive && (
                        <IconButton icon={Check} label="Registrar recebimento" onClick={() => setReceiving(row)} />
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {pageCount > 1 && (
              <nav
                className="flex items-center justify-between gap-3 border-t border-border px-4 py-3 text-xs text-muted-foreground"
                aria-label="Paginação"
              >
                <span>
                  Mostrando {(data.page - 1) * data.pageSize + 1}–{Math.min(data.page * data.pageSize, data.total)} de{" "}
                  {data.total}
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="icon-sm"
                    aria-label="Página anterior"
                    disabled={data.page === 1}
                    onClick={() => setPage(data.page - 1)}
                  >
                    <ChevronLeft size={16} />
                  </Button>
                  <span>
                    {data.page} de {pageCount}
                  </span>
                  <Button
                    variant="outline"
                    size="icon-sm"
                    aria-label="Próxima página"
                    disabled={data.page >= pageCount}
                    onClick={() => setPage(data.page + 1)}
                  >
                    <ChevronRight size={16} />
                  </Button>
                </div>
              </nav>
            )}
            <div className="flex flex-wrap items-center justify-end gap-x-6 gap-y-1 border-t border-border px-4 py-3 text-xs text-muted-foreground">
              <span>
                Líquido <strong className="text-foreground">{brl(data.filteredNet)}</strong>
              </span>
              <span>
                Recebido <strong className="text-[#047857]">{brl(data.filteredReceived)}</strong>
              </span>
              <span>
                Pendente <strong className="text-foreground">{brl(data.filteredPending)}</strong>
              </span>
            </div>
          </>
        ) : (
          <p className="border-t border-border/60 px-5 py-10 text-center text-sm text-muted-foreground">
            {activeFilters > 0 || mode !== "tudo"
              ? "Nenhum título neste período e com estes filtros."
              : "Nenhum título ainda. Use \"Nova conta a receber\" para lançar o primeiro."}
          </p>
        )}
      </div>

      {creating && reference && data && (
        <NewReceivableDialog
          reference={reference}
          today={data.today}
          company={filters.company ?? ""}
          onClose={() => setCreating(false)}
          onDone={(receivable: ReceivableDetail, seriesCount?: number) => {
            setCreating(false);
            toast.success(
              seriesCount
                ? `${seriesCount} títulos lançados, o primeiro vence em ${formatDate(receivable.dueDate)}.`
                : `Conta lançada: ${brl(receivable.net)}, vence em ${formatDate(receivable.dueDate)}.`,
            );
            changed();
          }}
        />
      )}
      {receiving && reference && data && (
        <ReceiveDialog
          row={receiving}
          reference={reference}
          today={data.today}
          onClose={() => setReceiving(null)}
          onDone={(receivable) => {
            setReceiving(null);
            toast.success(
              Number(receivable.pending) > 0
                ? `Recebimento parcial feito. Ainda faltam ${brl(receivable.pending)}.`
                : `Título recebido: ${receivable.description}.`,
            );
            changed();
          }}
        />
      )}
      {viewing && (
        <DetailDialog
          id={viewing}
          onClose={() => setViewing(null)}
          onChanged={changed}
          onReceive={(receivable) => {
            setViewing(null);
            setReceiving(receivable);
          }}
        />
      )}
      {seriesAction && (
        <SeriesDialog
          row={seriesAction.row}
          mode={seriesAction.mode}
          api={RECEIVABLE_SERIES_API}
          texts={RECEIVABLE_SERIES_TEXTS}
          onClose={() => setSeriesAction(null)}
          onDone={(message) => {
            setSeriesAction(null);
            toast.success(message);
            changed();
          }}
        />
      )}
      {delinquency && (
        <DelinquencyDialog
          onClose={() => setDelinquency(false)}
          onOpenTitle={(id) => {
            setDelinquency(false);
            setViewing(id);
          }}
        />
      )}

      <Sheet open={filtersOpen} onOpenChange={setFiltersOpen}>
        <SheetContent side="right" className="w-full gap-0 sm:max-w-[400px]">
          <SheetHeader className="border-b border-border/60">
            <SheetTitle>Filtros</SheetTitle>
            <SheetDescription>A lista muda enquanto você escolhe.</SheetDescription>
          </SheetHeader>
          <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-4">
            <FilterSelect
              label="Cliente"
              value={filters.customer ?? ""}
              options={(reference?.customers ?? []).map((c) => ({ id: c.id, label: c.nickname }))}
              onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, customer: value })))}
            />
            <FilterSelect
              label="Projeto"
              value={filters.project ?? ""}
              options={(reference?.projects ?? []).map((p) => ({ id: p.id, label: `PRJ-${p.code} · ${p.title}` }))}
              onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, project: value })))}
            />
            <FilterSelect
              label="Plano de contas"
              value={filters.category ?? ""}
              options={(reference ? revenueCategories(reference) : []).map((c) => ({
                id: c.id,
                label: `${c.code} ${c.name}`,
              }))}
              onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, category: value })))}
            />
            <FilterSelect
              label="Unidade"
              value={filters.unit ?? ""}
              options={(reference?.units ?? []).map((u) => ({ id: u.id, label: u.name }))}
              onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, unit: value })))}
            />
            <FilterSelect
              label="Centro de custo"
              value={filters.costCenter ?? ""}
              options={(reference?.costCenters ?? []).map((c) => ({ id: c.id, label: c.label }))}
              onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, costCenter: value })))}
            />
            <FilterSelect
              label="Situação"
              value={filters.situation ?? ""}
              options={SITUATION_FILTER}
              // Título cancelado só aparece no indicador próprio, então "Cancelada" não combina
              exclusiveIds={["cancelado"]}
              onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, situation: value })))}
            />
            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Período por
              <SearchSelect
                ariaLabel="Período por"
                value={dateField}
                options={DATE_FIELDS}
                onChange={(value) => resetPageAnd(() => setDateField(value as ReceivableDateField))}
                className="h-8 bg-card text-[13px] text-foreground"
              />
            </label>
          </div>
          <SheetFooter className="border-t border-border/60 sm:flex-row sm:justify-between">
            <Button
              variant="ghost"
              disabled={drawerFilters === 0}
              onClick={() =>
                resetPageAnd(() => {
                  setFilters((f): Record<string, string> => (f.company ? { company: f.company } : {}));
                  setDateField("vencimento");
                })
              }
            >
              Limpar filtros
            </Button>
            <Button onClick={() => setFiltersOpen(false)}>
              {data ? `Ver ${plural(data.total, "título", "títulos")}` : "Fechar"}
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
    </main>
  );
}
