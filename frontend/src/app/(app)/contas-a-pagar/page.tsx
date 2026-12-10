"use client";

import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ArrowUpRight,
  Ban,
  Barcode,
  CalendarClock,
  CalendarDays,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Columns3,
  Copy,
  Download,
  Eye,
  FileCheck2,
  FileSpreadsheet,
  FileUp,
  HandCoins,
  Hourglass,
  Info,
  Paperclip,
  PiggyBank,
  Plus,
  Receipt,
  Repeat,
  Replace,
  Search,
  SlidersHorizontal,
  Tags,
  Trash2,
  TriangleAlert,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { CompanyPicker } from "@/components/CompanyPicker";
import { PageSizePicker } from "@/components/PageSizePicker";
import { useScreenSearchParams, useTabMemoryKey } from "@/components/ScreenTabs";
import { keepAllowedCompanies, seesEveryCompany } from "@/lib/access";
import { useAuth } from "@/lib/auth-context";
import { readPreferredCompany } from "@/lib/preferred-company";
import { readPageSize, savePageSize, type PageSize } from "@/lib/page-size";
import { readTabMemory, remembered, rememberedDay, rememberedFilters, writeTabMemory } from "@/lib/tabs";
import { Fragment, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import {
  CARD,
  ErrorBox,
  MONEY_COL,
  NUM,
  OriginTag,
  PageHeader,
  ProvisionTag,
  SituationTag,
  TD,
  TH,
  Tag,
} from "@/components/finance";
import { IndicatorCard, type IndicatorTone } from "@/components/IndicatorCard";
import { ItemsPanel } from "@/components/ItemsPanel";
import { PeriodPicker } from "@/components/PeriodPicker";
import { PrintButton } from "@/components/PrintButton";
import { SortHead, useSort } from "@/components/RecordParts";
import { SavedFilters } from "@/components/SavedFilters";
import { MultiSearchSelect } from "@/components/MultiSearchSelect";
import { SearchSelect } from "@/components/SearchSelect";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  ApiError,
  type ExportFormat,
  exportPayables,
  printPayables,
  getPayable,
  getReference,
  listPayables,
} from "@/lib/api";
import { place } from "@/lib/nav";
import { projectReportHref } from "@/lib/projectReport";
import {
  brl,
  formatDate,
  monthRange,
  notifyPayablesChanged,
  periodLabel,
  plural,
  replacedMessage,
  replacesNote,
  reportDoneText,
  expenseCategories,
  seriesLabel,
  shiftRef,
  shownAllocations,
  SHIFT_LABELS,
  type Allocation,
  type DateField,
  type Indicator,
  type PayableDetail,
  type PayableList,
  type PayableRow,
  type PeriodMode,
  type Reference,
  type SortColumn,
  type Tab,
} from "@/lib/payables";
import { arrange } from "@/lib/sort";
import { cn } from "@/lib/utils";
import {
  attachedMessage,
  BatchAttachDialog,
  BatchPaymentDialog,
  ColumnsDialog,
  ConfirmDeleteDialog,
  DetailDialog,
  DuplicateDialog,
  NewPayableDialog,
  PAYABLE_SERIES_API,
  PAYABLE_SERIES_TEXTS,
  PaymentDialog,
  ReclassifyDialog,
  ReplaceProvisionDialog,
} from "./dialogs";
import { ImportDialog } from "./import-dialog";
import { IncentiveReceiptsDialog } from "./incentive-receipts";
import { PaymentSheetDialog } from "./payment-sheet-dialog";
import { ReceiptsDialog } from "./receipts-dialog";
import { SeriesDialog } from "@/components/SeriesDialog";

const COLUMNS: { id: string; label: string; sort?: SortColumn; numeric?: boolean; fixed?: boolean }[] = [
  { id: "vencimento", label: "Vencimento", sort: "vencimento", fixed: true },
  { id: "fornecedor", label: "Fornecedor", sort: "fornecedor", fixed: true },
  { id: "documento", label: "Documento", sort: "documento" },
  { id: "projeto", label: "Projeto", sort: "projeto" },
  { id: "categoria", label: "Plano de contas", sort: "categoria" },
  { id: "centro", label: "Centro de custo", sort: "centro" },
  { id: "forma", label: "Forma", sort: "forma" },
  { id: "empresa", label: "Empresa", sort: "empresa" },
  { id: "situacao", label: "Situação", sort: "situacao" },
  { id: "valor", label: "Valor", sort: "valor", numeric: true },
  { id: "pago", label: "Pago", sort: "pago", numeric: true },
  { id: "pendente", label: "Pendente", sort: "pendente", numeric: true },
];
const DEFAULT_COLUMNS = ["vencimento", "fornecedor", "projeto", "categoria", "situacao", "valor", "pendente"];

const INDICATORS: { id: Indicator; label: string; icon: LucideIcon; tone: IndicatorTone }[] = [
  { id: "total", label: "Total", icon: Wallet, tone: "azul" },
  { id: "pagos", label: "Pagos", icon: CircleCheck, tone: "verde" },
  { id: "pendentes", label: "Pendentes", icon: Hourglass, tone: "ceu" },
  { id: "vencidos", label: "Vencidos", icon: TriangleAlert, tone: "vermelho" },
  { id: "hoje", label: "Hoje", icon: CalendarClock, tone: "ambar" },
  { id: "avencer", label: "A vencer", icon: CalendarDays, tone: "neutro" },
  { id: "provisoes", label: "Provisões", icon: PiggyBank, tone: "roxo" },
  { id: "cancelados", label: "Canceladas", icon: Ban, tone: "cinza" },
];

const TABS: { id: Tab; label: string }[] = [
  { id: "todas", label: "Todas" },
  { id: "agrupados", label: "Planilhas e agrupados" },
  { id: "provisoes", label: "Provisões" },
  { id: "connect", label: "Do Connect" },
  { id: "relatorio", label: "Importados de relatório" },
];

const MODES: { id: PeriodMode; label: string }[] = [
  { id: "dia", label: "Dia" },
  { id: "semana", label: "Semana" },
  { id: "mes", label: "Mês" },
  { id: "ano", label: "Ano" },
  { id: "tudo", label: "Tudo" },
  { id: "periodo", label: "Período" },
];

const DATE_FIELDS: { id: DateField; label: string }[] = [
  { id: "vencimento", label: "Vencimento" },
  { id: "competencia", label: "Competência" },
  { id: "baixa", label: "Data da baixa" },
];

const SITUATION_FILTER = [
  { id: "a_vencer", label: "A vencer" },
  { id: "hoje", label: "Vence hoje" },
  { id: "vencido", label: "Vencida" },
  { id: "parcial", label: "Parcial" },
  { id: "pago", label: "Paga" },
  { id: "devolvido", label: "Devolvida" },
  { id: "cancelado", label: "Cancelada" },
  { id: "substituido", label: "Substituída" },
];

const KIND_FILTER = [
  { id: "real", label: "Conta real" },
  { id: "provisao", label: "Provisão" },
];

type Density = "comfortable" | "compact";
const PREFS_KEY = "financeiro:contas-a-pagar:exibicao";

/** Colunas e densidade que a pessoa escolheu; sem isso (ou com lixo no lugar), vale o padrão. */
function readPrefs(): { columns: string[]; density: Density } | null {
  try {
    const raw = JSON.parse(localStorage.getItem(PREFS_KEY) ?? "null");
    if (!raw || typeof raw !== "object") return null;
    const known = new Set(COLUMNS.map((column) => column.id));
    const chosen: unknown[] = Array.isArray(raw.columns) ? raw.columns : DEFAULT_COLUMNS;
    const columns = COLUMNS.filter(
      (column) => column.fixed || (chosen.includes(column.id) && known.has(column.id))
    ).map((column) => column.id);
    return { columns, density: raw.density === "compact" ? "compact" : "comfortable" };
  } catch {
    return null;
  }
}

function savePrefs(prefs: { columns: string[]; density: Density }) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // Sem armazenamento (janela privada): a escolha vale só até recarregar.
  }
}

function IconButton({
  icon: Icon,
  label,
  onClick,
  expanded,
  variant = "ghost",
  className,
}: {
  icon: LucideIcon;
  label: string;
  onClick: () => void;
  expanded?: boolean;
  variant?: "ghost" | "outline";
  className?: string;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant={variant}
          size="icon-sm"
          aria-label={label}
          aria-expanded={expanded}
          onClick={onClick}
          className={className}
        >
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
}: {
  label: string;
  value: string;
  options: { id: number | string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
      {label}
      <MultiSearchSelect
        ariaLabel={label}
        value={value}
        options={options}
        onChange={onChange}
        className="h-8 bg-card text-[13px] text-foreground"
      />
    </label>
  );
}

function PayeeCell({
  row,
  open,
  onToggle,
}: {
  row: PayableRow;
  open: boolean;
  onToggle: () => void;
}) {
  const detail = (
    <>
      <span className="font-medium text-brand-cinza-escuro">{row.payee}</span> <OriginTag origin={row.origin} />
      {row.series && (
        <Tag color="cinza" icon={Repeat}>
          {seriesLabel(row.series)}
        </Tag>
      )}
      {/* na densidade compacta a descrição fica numa linha só; o texto inteiro aparece ao passar o mouse */}
      <span
        title={row.description}
        className="block whitespace-pre-line text-xs font-normal text-muted-foreground in-data-[density=compact]:line-clamp-1"
      >
        {row.description}
        {row.documentNumber && ` · ${row.documentNumber}`}
        {row.itemCount > 0 && ` · ${plural(row.itemCount, "pessoa", "pessoas")}`}
        {row.replaces && ` · ${replacesNote(row.amount, row.replaces)}`}
        {row.docsLate && <span className="font-semibold text-[#b45309]"> · documentação atrasada</span>}
        {/* a conta mudou depois da planilha baixada (chave trocada, valor, pessoas): baixar de novo tira (fase 3) */}
        {row.sheetOutdated && (
          <span className="font-semibold text-[#b45309]"> · planilha desatualizada: baixe de novo</span>
        )}
      </span>
    </>
  );
  // A seta fica na margem da célula: com ou sem ela, o texto começa no mesmo ponto da coluna. Ela abre os itens ou,
  // na conta com rateio, a parte de cada projeto (reunião de 04/12/2026).
  const what = row.itemCount > 0 ? "os itens" : isSplit(row) ? "o rateio" : null;
  return (
    <div className="min-w-[160px]">
      {what && (
        <span className="absolute left-2 top-2">
          <IconButton
            icon={open ? ChevronDown : ChevronRight}
            label={open ? `Esconder ${what}` : `Mostrar ${what}`}
            expanded={open}
            onClick={onToggle}
          />
        </span>
      )}
      {detail}
    </div>
  );
}

/** Conta com rateio: o valor dividido entre projetos, num pagamento só. A seta da linha abre a parte de cada um. */
function isSplit(row: PayableRow): boolean {
  return row.allocations.length > 1;
}

function ProjectCell({ row }: { row: PayableRow }) {
  if (!row.allocations.length) return <span className="text-muted-foreground">—</span>;
  // Lista procurada por projeto: a conta com rateio mostra só o projeto procurado (reunião de 04/12/2026).
  const shown = shownAllocations(row);
  const note = row.projectPart ? (
    <span className="block text-xs font-normal text-muted-foreground">
      rateio entre {row.allocations.length} projetos
    </span>
  ) : null;
  if (shown.length > 3) {
    return (
      <span title={shown.map((a) => `PRJ-${a.code}: ${brl(a.amount)}`).join(", ")}>
        {shown.length} projetos
        {note}
      </span>
    );
  }
  // Cada código é uma peça só: a linha pode quebrar entre dois projetos, nunca no meio de "PRJ-1804".
  return (
    <span className="font-semibold text-brand-azul-deep">
      {shown.map((a, index) => (
        <Fragment key={a.projectId}>
          {index > 0 && ", "}
          <Link
            href={projectReportHref(a.code)}
            className="whitespace-nowrap hover:underline"
            title="Abrir o relatório do projeto"
            onClick={(event) => event.stopPropagation()}
          >
            PRJ-{a.code}
          </Link>
        </Fragment>
      ))}
      {note}
    </span>
  );
}

type SplitColumn = "projeto" | "valor";

/**
 * A parte de cada projeto da conta com rateio, embaixo da linha (reunião de 04/12/2026). Mostra todos os projetos,
 * com o procurado em destaque, e o valor de cada um no líquido, o mesmo da linha e do relatório do projeto.
 */
function SplitPanel({ row, reference }: { row: PayableRow; reference: Reference | null }) {
  const [sort, changeSort] = useSort<SplitColumn>();
  const searched = new Set(row.projectPart?.projectIds ?? []);
  const title = (projectId: number) => reference?.projects.find((project) => project.id === projectId)?.title;
  const share = (allocation: Allocation) => Number(allocation.share ?? allocation.amount);
  const value = (allocation: Allocation, column: SplitColumn) =>
    column === "valor" ? share(allocation) : allocation.code.padStart(12, "0");
  return (
    <div className="flex flex-col gap-2 text-[13px]">
      <p className="text-xs text-muted-foreground">
        {row.projectPart
          ? `A conta inteira é de ${brl(row.amount)}, rateada entre ${row.allocations.length} projetos, e é paga de uma vez: a baixa é da conta inteira. Em destaque, o projeto procurado.`
          : `Um pagamento só de ${brl(row.amount)}, rateado entre ${row.allocations.length} projetos.`}
      </p>
      <div className="max-w-xl rounded-xl border border-border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <SortHead label="Projeto" column="projeto" sort={sort} onSort={changeSort} />
              <SortHead label="Parte no valor" column="valor" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
            </TableRow>
          </TableHeader>
          <TableBody>
            {arrange(row.allocations, sort, value).map((allocation) => (
              <TableRow key={allocation.projectId} className={cn(searched.has(allocation.projectId) && "bg-brand-azul-deep/5")}>
                <TableCell className={cn(TD, "font-medium text-brand-cinza-escuro")}>
                  <Link href={projectReportHref(allocation.code)} className="hover:underline" title="Abrir o relatório do projeto">
                    PRJ-{allocation.code}
                  </Link>
                  {title(allocation.projectId) && <span className="text-muted-foreground"> · {title(allocation.projectId)}</span>}
                  {searched.has(allocation.projectId) && (
                    <span className="ml-2">
                      <Tag color="azul">procurado</Tag>
                    </span>
                  )}
                </TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(share(allocation))}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}

/** Só o número do documento: o do sistema antigo já vem como "NF 68", e o tipo repetia (Bruno, 27/11/2026). */
function DocumentCell({ row }: { row: PayableRow }) {
  return <>{row.documentNumber || "—"}</>;
}

function Cell({ row, column, open, onToggle }: { row: PayableRow; column: string; open: boolean; onToggle: () => void }) {
  const numeric = cn(TD, NUM);
  // a conta com rateio na lista procurada por projeto mostra a parte dele (a baixa continua sendo da conta inteira)
  const part = row.projectPart ?? row;
  switch (column) {
    case "vencimento":
      return <TableCell className={TD}>{formatDate(row.dueDate)}</TableCell>;
    case "fornecedor":
      return (
        <TableCell className={cn(TD, "relative whitespace-normal pl-11")}>
          <PayeeCell row={row} open={open} onToggle={onToggle} />
        </TableCell>
      );
    case "documento":
      return (
        <TableCell className={TD}>
          <DocumentCell row={row} />
        </TableCell>
      );
    case "projeto":
      return (
        <TableCell className={cn(TD, "whitespace-normal")}>
          <ProjectCell row={row} />
        </TableCell>
      );
    case "categoria":
      return <TableCell className={cn(TD, "whitespace-normal")}>{row.categoryName}</TableCell>;
    case "centro":
      return <TableCell className={TD}>{row.costCenterName}</TableCell>;
    case "forma":
      return <TableCell className={TD}>{row.paymentMethodName}</TableCell>;
    case "empresa":
      return <TableCell className={TD}>{row.companyName}</TableCell>;
    case "situacao":
      return (
        <TableCell className={TD}>
          <span className="flex flex-wrap gap-1">
            {row.type === "provisao" && <ProvisionTag />}
            <SituationTag situation={row.situation} />
          </span>
        </TableCell>
      );
    case "valor":
      return (
        <TableCell className={numeric}>
          {brl(part.amount)}
          <OfWhole row={row} whole={row.amount} />
        </TableCell>
      );
    case "pago":
      return (
        <TableCell className={cn(numeric, "text-[#047857]")}>
          {Number(part.paid) ? brl(part.paid) : "—"}
          <OfWhole row={row} whole={row.paid} />
        </TableCell>
      );
    default:
      return (
        <TableCell className={cn(numeric, "font-bold")}>
          {Number(part.pending) ? brl(part.pending) : "—"}
          <OfWhole row={row} whole={row.pending} />
        </TableCell>
      );
  }
}

/** Embaixo da parte do projeto procurado, o valor da conta inteira: a baixa é dela, não só da parte. */
function OfWhole({ row, whole }: { row: PayableRow; whole: string }) {
  if (!row.projectPart) return null;
  return <span className="block text-xs font-normal text-muted-foreground">de {brl(whole)}</span>;
}

/** A ordem lembrada, se a coluna ainda ordenar. */
function rememberedSort(value: unknown): { column: SortColumn; descending: boolean } | undefined {
  if (!value || typeof value !== "object") return undefined;
  const { column, descending } = value as { column?: unknown; descending?: unknown };
  const known = COLUMNS.find((option) => option.sort && option.sort === column)?.sort;
  return known ? { column: known, descending: descending === true } : undefined;
}

function PayablesContent({ linkedSearch }: { linkedSearch: string }) {
  const params = useScreenSearchParams();
  const linkedId = Number(params.get("conta")) || null;
  const { user } = useAuth();
  const memoryKey = useTabMemoryKey();
  // O endereço manda (link do Início, da busca, do relatório do projeto). Sem ele, a aba volta como estava antes do
  // F5, e a lista abre na empresa preferida da pessoa (reunião de 26/11/2026).
  const linked = [...params.keys()].some((key) => key !== "copia");
  const [memory] = useState(() => (linked ? null : readTabMemory(memoryKey)));

  const [mode, setMode] = useState<PeriodMode>(
    remembered(memory?.mode, MODES) ?? remembered(params.get("modo"), MODES) ?? "dia"
  );
  const [ref, setRef] = useState<string | null>(rememberedDay(memory?.ref) ?? null);
  const [rangeStart, setRangeStart] = useState(rememberedDay(memory?.rangeStart) ?? "");
  const [rangeEnd, setRangeEnd] = useState(rememberedDay(memory?.rangeEnd) ?? "");
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [dateField, setDateField] = useState<DateField>(remembered(memory?.dateField, DATE_FIELDS) ?? "vencimento");
  const [indicator, setIndicator] = useState<Indicator>(
    remembered(memory?.indicator, INDICATORS) ?? remembered(params.get("indicador"), INDICATORS) ?? "total"
  );
  const [tab, setTab] = useState<Tab>(remembered(memory?.tab, TABS) ?? remembered(params.get("aba"), TABS) ?? "todas");
  // `?projeto=ID` (vindo do relatório do projeto) já abre a lista só com as contas desse projeto
  const [filters, setFilters] = useState<Record<string, string>>(() => {
    const saved = rememberedFilters(memory?.filters);
    if (saved) return keepAllowedCompanies(saved, user);
    const project = params.get("projeto") ?? "";
    const start: Record<string, string> = {};
    if (/^\d+$/.test(project)) start.project = project;
    const preferred = linked ? "" : readPreferredCompany(user?.id);
    if (preferred) start.company = preferred;
    return keepAllowedCompanies(start, user);
  });
  const savedSearch = typeof memory?.search === "string" ? memory.search : linkedSearch;
  const [searchText, setSearchText] = useState(savedSearch);
  const [search, setSearch] = useState(savedSearch);
  const [sort, setSort] = useState<{ column: SortColumn; descending: boolean }>(
    () => rememberedSort(memory?.sort) ?? { column: "vencimento", descending: false }
  );
  const [page, setPage] = useState(typeof memory?.page === "number" && memory.page >= 1 ? memory.page : 1);
  const [pageSize, setPageSize] = useState<PageSize>(() => readPageSize("contas-a-pagar", user?.id));
  const [columns, setColumns] = useState(DEFAULT_COLUMNS);
  const [density, setDensity] = useState<Density>("comfortable");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [opened, setOpened] = useState<Record<number, PayableDetail>>({});
  // contas com rateio abertas: a parte de cada projeto embaixo da linha
  const [splitOpen, setSplitOpen] = useState<Set<number>>(new Set());

  const [data, setData] = useState<PayableList | null>(null);
  const [reference, setReference] = useState<Reference | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [referenceError, setReferenceError] = useState(false);
  const lastRequest = useRef(0);

  const [creating, setCreating] = useState(false);
  const [paying, setPaying] = useState<PayableRow | null>(null);
  const [sendingReceipts, setSendingReceipts] = useState<PayableRow | null>(null);
  const [sheetFor, setSheetFor] = useState<PayableRow | null>(null);
  // lançamento de incentivos da planilha nova: a baixa pelos comprovantes Pix (27/11/2026)
  const [payingByReceipts, setPayingByReceipts] = useState<PayableRow | null>(null);
  const [seriesAction, setSeriesAction] = useState<{ row: PayableRow; mode: "edit" | "cancel" } | null>(null);
  const [batchPaying, setBatchPaying] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [reclassifying, setReclassifying] = useState(false);
  const [duplicating, setDuplicating] = useState(false);
  const [replacing, setReplacing] = useState<PayableRow | null>(null);
  const [exporting, setExporting] = useState(false);
  const [importing, setImporting] = useState<"planilha" | "incentivos" | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  // A aba em que a conta abre: o clipe da lista abre direto em Documentos.
  const [viewingTab, setViewingTab] = useState("detalhes");
  const [attaching, setAttaching] = useState(false);
  const [choosingColumns, setChoosingColumns] = useState(false);

  useEffect(() => {
    // Só quando o texto digitado mudou a busca: o "Limpar filtros" já aplica a busca vazia na hora,
    // e repetir aqui, 300 ms depois, apagava a conta marcada nesse meio-tempo (visto no CI, 25/11).
    if (searchText === search) return;
    const timer = setTimeout(() => {
      setSearch(searchText);
      setPage(1);
      setSelected(new Set());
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
      tab,
      filters,
      search,
      sort: sort.column,
      descending: sort.descending,
      page,
      pageSize,
    }),
    [mode, ref, rangeStart, rangeEnd, dateField, indicator, tab, filters, search, sort, page, pageSize]
  );

  useEffect(() => {
    writeTabMemory(memoryKey, {
      mode,
      ref,
      rangeStart,
      rangeEnd,
      dateField,
      indicator,
      tab,
      filters,
      search: searchText,
      sort,
      page,
    });
  }, [memoryKey, mode, ref, rangeStart, rangeEnd, dateField, indicator, tab, filters, searchText, sort, page]);

  useEffect(() => {
    const saved = readPrefs();
    if (!saved) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a escolha salva só existe no navegador, depois da primeira tela
    setColumns(saved.columns);
    setDensity(saved.density);
  }, []);

  const load = useCallback(async () => {
    // Clicar rápido no período dispara vários pedidos: só vale a resposta do último.
    const request = ++lastRequest.current;
    setError(null);
    try {
      const list = await listPayables(query);
      if (request !== lastRequest.current) return;
      // A última conta da página saiu da lista: volta para a última página que ainda existe.
      if (!list.items.length && list.total > 0 && list.page > 1) {
        setPage(Math.ceil(list.total / list.pageSize));
        return;
      }
      setData(list);
    } catch (err) {
      if (request !== lastRequest.current) return;
      // Sem valores antigos na tela: eles pareceriam ser os do período novo.
      setData(null);
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar as contas");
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

  // Link do Início: vai para o dia da conta e abre os itens, ou o detalhe se ela não tiver itens. Uma vez por link:
  // a aba que volta para a frente refaz os efeitos, e o período que a pessoa escolheu depois não pode ser desfeito.
  const linkHandled = useRef<number | null>(null);
  useEffect(() => {
    if (!linkedId || linkHandled.current === linkedId) return;
    linkHandled.current = linkedId;
    getPayable(linkedId).then(
      (payable) => {
        setMode("dia");
        setRef(payable.dueDate);
        if (payable.items.length) setOpened((current) => ({ ...current, [payable.id]: payable }));
        else {
          setViewingTab("detalhes");
          setViewing(payable.id);
        }
      },
      () => toast.error("Conta não encontrada")
    );
  }, [linkedId]);

  const effectiveRef = ref ?? data?.today ?? "";

  function openDetail(id: number, tab = "detalhes") {
    setViewingTab(tab);
    setViewing(id);
  }

  /** As setas ao lado da data: um dia, uma semana, um mês ou um ano para trás ou para a frente. */
  function shift(step: -1 | 1) {
    const next = effectiveRef ? shiftRef(mode, effectiveRef, step) : null;
    if (next) resetPageAnd(() => setRef(next));
  }
  const shiftLabels = SHIFT_LABELS[mode];

  function changed() {
    setSelected(new Set());
    setOpened({});
    notifyPayablesChanged();
    void load();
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

  function resetPageAnd(action: () => void) {
    action();
    setPage(1);
    setSelected(new Set());
  }

  async function toggleItems(row: PayableRow) {
    if (!row.itemCount && isSplit(row)) {
      setSplitOpen((current) => {
        const next = new Set(current);
        if (!next.delete(row.id)) next.add(row.id);
        return next;
      });
      return;
    }
    if (opened[row.id]) {
      setOpened((current) => {
        const next = { ...current };
        delete next[row.id];
        return next;
      });
      return;
    }
    try {
      const payable = await getPayable(row.id);
      setOpened((current) => ({ ...current, [row.id]: payable }));
    } catch {
      toast.error("Não foi possível abrir os itens");
    }
  }

  function changePage(next: number) {
    setPage(next);
    setSelected(new Set());
  }

  function changePageSize(next: PageSize) {
    savePageSize("contas-a-pagar", user?.id, next);
    resetPageAnd(() => setPageSize(next));
  }

  function changeSort(column: SortColumn) {
    setSelected(new Set());
    setSort((current) => ({
      column,
      descending: current.column === column ? !current.descending : false,
    }));
  }

  function toggleSelected(id: number, checked: boolean) {
    setSelected((current) => {
      const next = new Set(current);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  async function copyBarcode(barcode: string) {
    try {
      await navigator.clipboard.writeText(barcode);
      toast.success("Código de barras copiado.");
    } catch {
      toast.error("Não foi possível copiar. Abra os detalhes da conta.");
    }
  }

  async function exportList(format: ExportFormat) {
    setExporting(true);
    try {
      const url = URL.createObjectURL(await exportPayables(query, format));
      const link = document.createElement("a");
      link.href = url;
      link.download = `contas-a-pagar-${data?.today ?? "lista"}.${format}`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Não foi possível exportar");
    } finally {
      setExporting(false);
    }
  }

  // Só os filtros da gaveta: busca e indicador ficam à vista e se explicam sozinhos.
  const chosenFilters = Object.entries(filters).filter(([key, value]) => key !== "company" && value).length;
  const drawerFilters = chosenFilters + (dateField !== "vencimento" ? 1 : 0) + (tab !== "todas" ? 1 : 0);
  const activeFilters =
    chosenFilters +
    (dateField !== "vencimento" ? 1 : 0) +
    (search ? 1 : 0) +
    (indicator !== "total" ? 1 : 0) +
    (tab !== "todas" ? 1 : 0);
  const rows = data?.items ?? [];
  const visibleColumns = COLUMNS.filter((column) => columns.includes(column.id));
  const allSelected = rows.length > 0 && rows.every((row) => selected.has(row.id));
  const pageCount = data ? Math.max(1, Math.ceil(data.total / data.pageSize)) : 1;
  const selectedRows = rows.filter((row) => selected.has(row.id));

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      <PageHeader
        {...place("/contas-a-pagar")}
        icon={ArrowUpRight}
        actions={
          <div className="flex flex-wrap gap-2">
            {reference && (
              <CompanyPicker
                companies={reference.companies}
                value={filters.company ?? ""}
                onChange={(company) => resetPageAnd(() => setFilters((f) => ({ ...f, company })))}
              />
            )}
            <Button variant="outline" onClick={() => setImporting("incentivos")} disabled={!reference}>
              <HandCoins size={16} />
              Carregar incentivos
            </Button>
            <Button variant="outline" onClick={() => setImporting("planilha")} disabled={!reference}>
              <FileUp size={16} />
              Importar planilha
            </Button>
            <Button onClick={() => setCreating(true)} disabled={!reference}>
              <Plus size={16} />
              Nova conta a pagar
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
            message="Não foi possível carregar os cadastros. Sem eles, não dá para lançar nem dar baixa."
            onRetry={loadReference}
          />
        </div>
      )}

      <div data-tour="indicadores" className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        {INDICATORS.map((option, index) => {
          const value = data?.indicators[option.id];
          return (
            <IndicatorCard
              key={option.id}
              index={index}
              label={option.label}
              icon={option.icon}
              tone={option.tone}
              active={indicator === option.id}
              danger={option.id === "vencidos" && Boolean(value?.count)}
              value={value ? brl(value.value) : "—"}
              count={value ? plural(value.count, "conta", "contas") : "\u00a0"}
              onClick={() => resetPageAnd(() => setIndicator(option.id))}
            />
          );
        })}
      </div>

      <div className={CARD}>
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-4">
          <div data-tour="barra" className="flex flex-wrap items-center gap-2">
            {data && shiftLabels && (
              <IconButton variant="outline" icon={ChevronLeft} label={shiftLabels[0]} onClick={() => shift(-1)} />
            )}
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
            {data && shiftLabels && (
              <IconButton variant="outline" icon={ChevronRight} label={shiftLabels[1]} onClick={() => shift(1)} />
            )}
            <Select
              value={mode}
              onValueChange={(next) => changeMode(next as PeriodMode)}
            >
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
            <PrintButton load={() => printPayables(query)} />
            <Button variant="outline" className="h-9 gap-2 bg-card font-normal" onClick={() => setChoosingColumns(true)}>
              <Columns3 size={16} />
              Colunas
            </Button>
            <PageSizePicker value={pageSize} onChange={changePageSize} />
            <SavedFilters
              screen="contas-a-pagar"
              className="h-9 gap-2 bg-card font-normal"
              value={{ filters, dateField, tab, indicator, search: searchText, sort, columns, density }}
              onApply={(saved) => {
                resetPageAnd(() => {
                  setFilters(keepAllowedCompanies(saved.filters, user));
                  setDateField(saved.dateField);
                  setTab(saved.tab);
                  setIndicator(saved.indicator);
                  setSearchText(saved.search);
                  setSearch(saved.search);
                  setSort(saved.sort);
                });
                // as colunas fixas ficam sempre; as que não existem mais somem
                const chosen = COLUMNS.filter((column) => column.fixed || saved.columns.includes(column.id)).map(
                  (column) => column.id
                );
                const nextDensity: Density = saved.density === "compact" ? "compact" : "comfortable";
                setColumns(chosen);
                setDensity(nextDensity);
                savePrefs({ columns: chosen, density: nextDensity });
              }}
            />
          </div>
          <div data-tour="busca" className="relative w-full max-w-[300px]">
            <Search size={16} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-brand-cinza-escuro/40" />
            <Input
              className="bg-card pl-8"
              aria-label="Buscar conta, fornecedor, NF, projeto ou valor"
              placeholder="Buscar conta, fornecedor, projeto ou valor…"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
            />
          </div>
        </div>


        {(selected.size > 0 || activeFilters > 0) && (
        <div className="flex flex-wrap items-center gap-3 border-t border-border/60 px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {selected.size ? (
              <>
                <strong>{plural(selected.size, "selecionada", "selecionadas")}</strong>
                <Button
                  size="sm"
                  className="h-[30px] bg-brand-verde text-[#053d27] hover:bg-[#00b56b]"
                  onClick={() => setBatchPaying(true)}
                >
                  <CheckCheck size={16} />
                  Dar baixa
                </Button>
                <Button variant="ghost" size="sm" className="h-[30px]" disabled={!reference} onClick={() => setReclassifying(true)}>
                  <Tags size={16} />
                  Reclassificar
                </Button>
                <Button variant="ghost" size="sm" className="h-[30px]" onClick={() => setAttaching(true)}>
                  <Paperclip size={16} />
                  Anexar
                </Button>
                <Button variant="ghost" size="sm" className="h-[30px]" onClick={() => setDuplicating(true)}>
                  <Copy size={16} />
                  Duplicar
                </Button>
                <Button variant="ghost" size="sm" className="h-[30px]" onClick={() => setDeleting(true)}>
                  <Trash2 size={16} />
                  Excluir
                </Button>
              </>
            ) : (
              <>
                {activeFilters > 0 && (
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
                        setTab("todas");
                      })
                    }
                  >
                    Limpar filtros ({activeFilters})
                  </Button>
                )}
              </>
            )}
          </div>
        </div>
        )}

        {(indicator === "cancelados" || (filters.situation ?? "").split(",").includes("cancelado")) && (
          <p className="flex items-start gap-2 border-t border-border/60 bg-muted/40 px-4 py-2.5 text-xs text-muted-foreground">
            <Info size={14} className="mt-0.5 shrink-0" aria-hidden />
            Conta cancelada não vale: não entra nos totais e não é paga, mas fica guardada com o motivo e o histórico. Para
            ver o motivo, abra a conta.
          </p>
        )}

        {!data ? (
          !error && (
            <div className="flex justify-center p-8">
              <Spinner aria-label="Carregando" className="size-6 text-brand-cinza-escuro/70" />
            </div>
          )
        ) : rows.length ? (
          <>
            <Table
              data-tour="lista"
              className="border-t border-border/60 data-[density=compact]:[&_td:not([colspan])]:py-1.5"
              data-density={density}
            >
              <TableHeader className="[&_tr]:border-border/60">
                <TableRow>
                  <TableHead className={cn(TH, "w-9")}>
                    <Checkbox
                      aria-label="Selecionar todas da página"
                      checked={allSelected}
                      onCheckedChange={(checked) =>
                        setSelected(checked ? new Set(rows.map((row) => row.id)) : new Set())
                      }
                    />
                  </TableHead>
                  {visibleColumns.map((column) => {
                    const sorted = column.sort && sort.column === column.sort;
                    return (
                      <TableHead
                        key={column.id}
                        className={cn(TH, column.numeric && NUM, column.id === "fornecedor" && "pl-11")}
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
                            onClick={() => changeSort(column.sort as SortColumn)}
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
                {rows.map((row, index) => {
                  const detail = opened[row.id];
                  return (
                    <Fragment key={row.id}>
                      <TableRow
                        data-state={selected.has(row.id) ? "selected" : undefined}
                        // Clicar na linha abre a conta (baixas, documentos e edição). Quem clica num botão,
                        // link, caixa de seleção ou campo dentro da linha continua só fazendo o que clicou.
                        onClick={(event) => {
                          if ((event.target as HTMLElement).closest("button, a, input, label, [role='checkbox']")) return;
                          openDetail(row.id);
                        }}
                        // Linhas alternadas em cinza: o índice vale só para as contas, e o painel de itens aberto não entra na conta.
                        className={cn(
                          "cursor-pointer",
                          index % 2 === 1 && "bg-[#f1f5f9]",
                          "hover:bg-[#e6ecf4] data-[state=selected]:bg-accent"
                        )}
                      >
                        <TableCell className={TD}>
                          <Checkbox
                            aria-label={`Selecionar ${row.description}`}
                            checked={selected.has(row.id)}
                            onCheckedChange={(checked) => toggleSelected(row.id, checked === true)}
                          />
                        </TableCell>
                        {visibleColumns.map((column) => (
                          <Cell
                            key={column.id}
                            row={row}
                            column={column.id}
                            open={Boolean(detail) || splitOpen.has(row.id)}
                            onToggle={() => toggleItems(row)}
                          />
                        ))}
                        <TableCell className={cn(TD, "whitespace-nowrap px-2 text-left")}>
                          <IconButton icon={Eye} label="Ver detalhes" onClick={() => openDetail(row.id)} />
                          {/* O clipe fica sempre: verde com documento, cinza sem (aí abre para anexar). */}
                          <IconButton
                            icon={Paperclip}
                            label={
                              row.attachmentCount
                                ? `Ver documentos (${row.attachmentCount})`
                                : "Anexar documento"
                            }
                            onClick={() => openDetail(row.id, "documentos")}
                            className={row.attachmentCount ? "text-brand-azul-deep hover:text-brand-azul-deep" : "text-brand-cinza-escuro/35"}
                          />
                          {row.canPayDirectly && (
                            <IconButton icon={Check} label="Dar baixa" onClick={() => setPaying(row)} />
                          )}
                          {row.paidByReceipts && Number(row.pending) > 0 && (
                            <IconButton
                              icon={FileCheck2}
                              label="Baixar pelos comprovantes"
                              onClick={() => setPayingByReceipts(row)}
                            />
                          )}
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
                              label="Cancelar as contas da série"
                              onClick={() => setSeriesAction({ row, mode: "cancel" })}
                            />
                          )}
                          {row.origin === "connect" && row.type === "real" && Number(row.pending) > 0 && seesEveryCompany(user) && (
                            <IconButton
                              icon={FileSpreadsheet}
                              label="Baixar planilha de pagamento"
                              onClick={() => setSheetFor(row)}
                            />
                          )}
                          {row.origin === "connect" && row.type === "real" && Number(row.pending) > 0 && seesEveryCompany(user) && (
                            <IconButton
                              icon={Receipt}
                              label="Enviar comprovantes"
                              onClick={() => setSendingReceipts(row)}
                            />
                          )}
                          {row.canReplace && (
                            <IconButton icon={Replace} label="Substituir pelo valor real" onClick={() => setReplacing(row)} />
                          )}
                          {row.barcode && Number(row.pending) > 0 && (
                            <IconButton
                              icon={Barcode}
                              label="Copiar código de barras"
                              onClick={() => copyBarcode(row.barcode as string)}
                            />
                          )}
                        </TableCell>
                      </TableRow>
                      {detail && (
                        <TableRow className="hover:bg-transparent">
                          <TableCell colSpan={visibleColumns.length + 2} className="bg-muted/60 p-4 whitespace-normal">
                            <ItemsPanel payable={detail} />
                          </TableCell>
                        </TableRow>
                      )}
                      {!detail && splitOpen.has(row.id) && isSplit(row) && (
                        <TableRow className="hover:bg-transparent">
                          <TableCell colSpan={visibleColumns.length + 2} className="bg-muted/60 p-4 whitespace-normal">
                            <SplitPanel row={row} reference={reference} />
                          </TableCell>
                        </TableRow>
                      )}
                    </Fragment>
                  );
                })}
              </TableBody>
            </Table>
            {pageCount > 1 && (
              <nav className="flex items-center justify-between gap-3 border-t border-border px-4 py-3 text-xs text-muted-foreground" aria-label="Paginação">
                <span>
                  Mostrando {(data.page - 1) * data.pageSize + 1}–{Math.min(data.page * data.pageSize, data.total)} de {data.total}
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="icon-sm"
                    aria-label="Página anterior"
                    disabled={data.page === 1}
                    onClick={() => changePage(data.page - 1)}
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
                    onClick={() => changePage(data.page + 1)}
                  >
                    <ChevronRight size={16} />
                  </Button>
                </div>
              </nav>
            )}
          </>
        ) : (
          <p className="px-5 py-8 text-center text-sm text-muted-foreground">
            {activeFilters
              ? "Nenhuma conta com esses filtros."
              : mode === "tudo"
                ? "Nenhuma conta lançada ainda."
                : mode === "periodo"
                  ? `Nenhuma conta de ${formatDate(rangeStart)} a ${formatDate(rangeEnd)}.`
                  : `Nenhuma conta em ${periodLabel(mode, effectiveRef)}. Veja semana ou mês no seletor acima.`}
          </p>
        )}
      </div>

      {creating && reference && data && (
        <NewPayableDialog
          reference={reference}
          today={data.today}
          company={filters.company ?? ""}
          onClose={() => setCreating(false)}
          onDone={(payable, seriesCount) => {
            setCreating(false);
            toast.success(
              seriesCount
                ? `${seriesCount} contas lançadas, a primeira vence em ${formatDate(payable.dueDate)}.`
                : `Conta lançada: ${brl(payable.amount)}, vence em ${formatDate(payable.dueDate)}.`
            );
            changed();
          }}
        />
      )}
      {paying && reference && data && (
        <PaymentDialog
          row={paying}
          reference={reference}
          today={data.today}
          onClose={() => setPaying(null)}
          onDone={(payable) => {
            setPaying(null);
            toast.success(
              Number(payable.pending) > 0
                ? `Baixa parcial feita. Ainda faltam ${brl(payable.pending)}.`
                : `Conta paga: ${payable.description}.`
            );
            changed();
          }}
        />
      )}
      {seriesAction && (
        <SeriesDialog
          row={seriesAction.row}
          mode={seriesAction.mode}
          api={PAYABLE_SERIES_API}
          texts={PAYABLE_SERIES_TEXTS}
          onClose={() => setSeriesAction(null)}
          onDone={(message) => {
            setSeriesAction(null);
            toast.success(message);
            changed();
          }}
        />
      )}
      {payingByReceipts && reference && (
        <IncentiveReceiptsDialog
          row={payingByReceipts}
          reference={reference}
          onClose={() => setPayingByReceipts(null)}
          onDone={(count, total) => {
            setPayingByReceipts(null);
            toast.success(
              `Baixa feita pelos comprovantes: ${plural(count, "pessoa", "pessoas")}, ${brl(total)}. O comprovante de cada uma está nela.`
            );
            changed();
          }}
        />
      )}
      {sheetFor && (
        <PaymentSheetDialog
          row={sheetFor}
          onClose={() => setSheetFor(null)}
          onDone={() => {
            setSheetFor(null);
            changed(); // a conta guardou quando a planilha saiu (e o histórico, quem gerou)
          }}
        />
      )}
      {sendingReceipts && reference && (
        <ReceiptsDialog
          payable={sendingReceipts}
          reference={reference}
          onClose={() => {
            setSendingReceipts(null);
            changed();
          }}
          onDone={changed}
        />
      )}
      {batchPaying && reference && data && (
        <BatchPaymentDialog
          rows={selectedRows}
          reference={reference}
          today={data.today}
          onClose={() => setBatchPaying(false)}
          onDone={(total, count, notAttached) => {
            setBatchPaying(false);
            toast.success(`Baixa feita em ${plural(count, "conta", "contas")}: ${brl(total)}, com os comprovantes.`);
            if (notAttached.length) {
              toast.error(`O comprovante não foi anexado em: ${notAttached.join(", ")}. Anexe pela conta.`);
            }
            changed();
          }}
        />
      )}
      {deleting && (
        <ConfirmDeleteDialog
          rows={selectedRows}
          onClose={() => setDeleting(false)}
          onDone={(count) => {
            setDeleting(false);
            toast.success(`${plural(count, "conta excluída", "contas excluídas")}.`);
            changed();
          }}
        />
      )}
      {reclassifying && reference && (
        <ReclassifyDialog
          rows={selectedRows}
          reference={reference}
          onClose={() => setReclassifying(false)}
          onDone={(message) => {
            setReclassifying(false);
            toast.success(message);
            changed();
          }}
        />
      )}
      {attaching && (
        <BatchAttachDialog
          rows={selectedRows}
          onClose={() => setAttaching(false)}
          onDone={(count, skipped) => {
            setAttaching(false);
            toast.success(attachedMessage(count, skipped));
            changed();
          }}
        />
      )}
      {duplicating && (
        <DuplicateDialog
          rows={selectedRows}
          onClose={() => setDuplicating(false)}
          onDone={(count) => {
            setDuplicating(false);
            toast.success(`${plural(count, "conta duplicada", "contas duplicadas")} para o mês seguinte.`);
            changed();
          }}
        />
      )}
      {replacing && reference && (
        <ReplaceProvisionDialog
          row={replacing}
          reference={reference}
          onClose={() => setReplacing(null)}
          onDone={(real) => {
            toast.success(replacedMessage(real.amount, replacing.amount));
            setReplacing(null);
            changed();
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
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Grupo de lançamentos
            <SearchSelect
              ariaLabel="Grupo de lançamentos"
              value={tab}
              options={TABS.map((option) => ({ id: option.id, label: `${option.label} (${data?.tabs[option.id] ?? 0})` }))}
              onChange={(value) => resetPageAnd(() => setTab(value as Tab))}
              className="h-8 bg-card text-[13px] text-foreground"
            />
          </label>
          <FilterSelect
            label="Fornecedor"
            value={filters.supplier ?? ""}
            options={(reference?.suppliers ?? []).map((s) => ({ id: s.id, label: s.nickname }))}
            onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, supplier: value })))}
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
            options={(reference ? expenseCategories(reference) : []).map((c) => ({ id: c.id, label: `${c.code} ${c.name}` }))}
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
            label="Forma"
            value={filters.paymentMethod ?? ""}
            options={(reference?.paymentMethods ?? []).map((m) => ({ id: m.id, label: m.name }))}
            onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, paymentMethod: value })))}
          />
          <FilterSelect
            label="Situação"
            value={filters.situation ?? ""}
            options={SITUATION_FILTER}
            onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, situation: value })))}
          />
          <FilterSelect
            label="Tipo"
            value={filters.kind ?? ""}
            options={KIND_FILTER}
            onChange={(value) => resetPageAnd(() => setFilters((f) => ({ ...f, kind: value })))}
          />
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Período por
            <SearchSelect
              ariaLabel="Período por"
              value={dateField}
              options={DATE_FIELDS}
              onChange={(value) => resetPageAnd(() => setDateField(value as DateField))}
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
                  setTab("todas");
                })
              }
            >
              Limpar filtros
            </Button>
            <Button onClick={() => setFiltersOpen(false)}>
              {data ? `Ver ${plural(data.total, "conta", "contas")}` : "Fechar"}
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
      {importing && reference && data && (
        <ImportDialog
          key={importing}
          kind={importing === "incentivos" ? "incentivos" : undefined}
          reference={reference}
          today={data.today}
          onClose={() => setImporting(null)}
          onReportDone={(result) => {
            setImporting(null);
            toast.success(reportDoneText(result));
            // A lista passa a mostrar as contas importadas, em qualquer data.
            resetPageAnd(() => {
              setMode("tudo");
              setTab("relatorio");
              setIndicator("total");
              setFilters({});
              setSearchText("");
              setSearch("");
            });
            changed();
          }}
          onDone={(result) => {
            setImporting(null);
            toast.success(
              `${plural(result.count, "lançamento criado", "lançamentos criados")}, ${plural(result.items, "item", "itens")}, ${brl(result.total)}.`
            );
            // A lista passa a mostrar o que acabou de entrar, em qualquer data.
            resetPageAnd(() => {
              setMode("tudo");
              setTab("agrupados");
              setIndicator("total");
              setFilters({});
              setSearchText("");
              setSearch("");
            });
            changed();
          }}
        />
      )}
      {viewing && data && reference && (
        <DetailDialog
          id={viewing}
          initialTab={viewingTab}
          today={data.today}
          reference={reference}
          onClose={() => setViewing(null)}
          onChanged={changed}
          onReplace={(payable) => {
            setViewing(null);
            setReplacing(payable);
          }}
        />
      )}
      {choosingColumns && (
        <ColumnsDialog
          columns={COLUMNS}
          defaults={DEFAULT_COLUMNS}
          selected={columns}
          density={density}
          onClose={() => setChoosingColumns(false)}
          onApply={(next, nextDensity) => {
            setColumns(next);
            setDensity(nextDensity);
            savePrefs({ columns: next, density: nextDensity });
            setChoosingColumns(false);
          }}
        />
      )}
    </main>
  );
}

export default function PayablesPage() {
  return (
    <Suspense>
      <PayablesByUrl />
    </Suspense>
  );
}

/** A busca geral do topo manda `?busca=`: a lista recomeça com ela. */
function PayablesByUrl() {
  const linkedSearch = useScreenSearchParams().get("busca") ?? "";
  return <PayablesContent key={linkedSearch} linkedSearch={linkedSearch} />;
}
