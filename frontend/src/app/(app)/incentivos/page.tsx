"use client";

import {
  ArrowUpRight,
  CalendarClock,
  ChevronDown,
  CalendarDays,
  CircleCheck,
  FileUp,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { CARD, ErrorBox, NUM, PageHeader, SituationTag, TD, TH, situationLabel } from "@/components/finance";
import { IndicatorCard, type IndicatorTone } from "@/components/IndicatorCard";
import { ItemsPanel } from "@/components/ItemsPanel";
import { PeriodPicker } from "@/components/PeriodPicker";
import { SortHead, useSort } from "@/components/RecordParts";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError, getPayable, getReference } from "@/lib/api";
import {
  getIncentiveAgenda,
  groupByDay,
  overdueNotice,
  peopleText,
  type Agenda,
  type AgendaRow,
  type Bucket,
} from "@/lib/incentives";
import {
  brl,
  formatDate,
  monthRange,
  periodLabel,
  plural,
  type PayableDetail,
  type PeriodMode,
  type Reference,
} from "@/lib/payables";
import { arrange, type SortValue } from "@/lib/sort";
import { cn } from "@/lib/utils";
import { ImportDialog } from "../contas-a-pagar/import-dialog";
import { IncentiveActions } from "./actions";

type Group = "a_vencer" | "hoje" | "vencido" | "pago";
/** Lançamento ordena pela data, que vem na frente do nome. */
type Column = "dueDate" | "project" | "people" | "amount" | "pending" | "situation";

function sortValue({ row }: { row: AgendaRow }, column: Column): SortValue {
  if (column === "dueDate") return row.dueDate;
  if (column === "project") return row.projectCodes.join(", ");
  if (column === "people") return row.people;
  if (column === "situation") return situationLabel(row.situation);
  return Number(row[column]);
}

const MODES: { id: PeriodMode; label: string }[] = [
  { id: "dia", label: "Dia" },
  { id: "semana", label: "Semana" },
  { id: "mes", label: "Mês" },
  { id: "ano", label: "Ano" },
  { id: "tudo", label: "Tudo" },
  { id: "periodo", label: "Período" },
];

const GROUPS: { id: Group; label: string; icon: LucideIcon; tone: IndicatorTone }[] = [
  { id: "vencido", label: "Vencidos", icon: TriangleAlert, tone: "vermelho" },
  { id: "hoje", label: "Vencem hoje", icon: CalendarClock, tone: "ambar" },
  { id: "a_vencer", label: "A vencer", icon: CalendarDays, tone: "neutro" },
  { id: "pago", label: "Pagos", icon: CircleCheck, tone: "verde" },
];

// Que situação da conta cai em qual grupo (a mesma regra do servidor)
const GROUP_OF: Record<string, Group> = {
  a_vencer: "a_vencer",
  parcial: "a_vencer",
  hoje: "hoje",
  vencido: "vencido",
  devolvido: "vencido",
  pago: "pago",
};

function bucketText(bucket: Bucket): string {
  return bucket.count ? `${plural(bucket.count, "lançamento", "lançamentos")} · ${peopleText(bucket.people)}` : " ";
}

export default function IncentiveAgendaPage() {
  const [mode, setMode] = useState<PeriodMode>("mes");
  const [ref, setRef] = useState<string | null>(null);
  const [rangeStart, setRangeStart] = useState("");
  const [rangeEnd, setRangeEnd] = useState("");
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [filter, setFilter] = useState<Group | null>(null);
  const [data, setData] = useState<Agenda | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reference, setReference] = useState<Reference | null>(null);
  const [importing, setImporting] = useState(false);
  // As pessoas de cada lançamento aberto, buscadas quando a pessoa clica na seta
  const [opened, setOpened] = useState<Record<number, PayableDetail>>({});
  const [loadingRow, setLoadingRow] = useState<number | null>(null);
  const [sort, changeSort] = useSort<Column>();

  async function togglePeople(id: number) {
    if (opened[id]) {
      setOpened((current) => {
        const next = { ...current };
        delete next[id];
        return next;
      });
      return;
    }
    setLoadingRow(id);
    try {
      const detail = await getPayable(id);
      setOpened((current) => ({ ...current, [id]: detail }));
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Não foi possível abrir as pessoas deste lançamento");
    } finally {
      setLoadingRow(null);
    }
  }

  useEffect(() => {
    // Os cadastros que a planilha usa (projeto, empresa, categoria...). Sem eles, só o botão fica desligado.
    getReference().then(setReference, () => undefined);
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await getIncentiveAgenda({ mode, ref, start: rangeStart, end: rangeEnd }));
    } catch (err) {
      setData(null);
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar os incentivos");
    }
  }, [mode, ref, rangeStart, rangeEnd]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da tela quando o período muda
    void load();
  }, [load]);

  function changeMode(next: PeriodMode) {
    // O período livre começa no mês que estava à vista, e a pessoa ajusta as duas datas.
    if (next === "periodo" && !rangeStart && data) {
      const month = monthRange(data.rangeStart ?? data.today);
      setRangeStart(month.start);
      setRangeEnd(month.end);
    }
    setMode(next);
    if (next === "periodo") setCalendarOpen(true);
  }

  function applyDates(start: string, end: string) {
    if (start === end) {
      setMode("dia");
      setRef(start);
    } else {
      setMode("periodo");
      setRangeStart(start);
      setRangeEnd(end);
    }
  }

  const shownRows = data ? data.rows.filter((row) => !filter || GROUP_OF[row.situation] === filter) : [];
  const days = data ? groupByDay(shownRows, data.today) : [];
  // sem ordem escolhida, por data (como sempre); a cor de atrasada vem do dia
  const listed = arrange(
    days.flatMap((day) => day.rows.map((row) => ({ row, late: day.late }))),
    sort,
    sortValue
  );
  const notice = data ? overdueNotice(data.overdueAll, data.summary.vencido) : null;
  const viewLabel = data
    ? data.rangeStart && data.rangeEnd
      ? `${formatDate(data.rangeStart)} até ${formatDate(data.rangeEnd)}`
      : "Todo o período"
    : "";

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      {/* Fora do menu desde 18/11 (engavetada): o título não vem do menu. */}
      <PageHeader
        section="Relatórios"
        title="Incentivos"
        icon={CalendarClock}
        subtitle="Cada data de pagamento dos incentivos, com as pessoas e a situação. Quem paga e dá a baixa continua no Contas a pagar."
        actions={
          <Button onClick={() => setImporting(true)} disabled={!reference}>
            <FileUp size={16} />
            Carregar incentivos
          </Button>
        }
      />

      {error && (
        <div className="mb-4">
          <ErrorBox message={error} onRetry={load} />
        </div>
      )}

      {notice && (
        <Alert variant="destructive" className="mb-4">
          <AlertDescription>
            {notice}{" "}
            <Button variant="link" className="h-auto p-0 font-semibold text-inherit" onClick={() => changeMode("tudo")}>
              Ver todos os períodos
            </Button>
          </AlertDescription>
        </Alert>
      )}

      <div data-tour="indicadores" className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        {GROUPS.map((option, index) => {
          const bucket = data?.summary[option.id];
          return (
            <IndicatorCard
              key={option.id}
              index={index}
              label={option.label}
              icon={option.icon}
              tone={option.tone}
              active={filter === option.id}
              danger={option.id === "vencido" && Boolean(bucket?.count)}
              value={bucket ? brl(bucket.total) : "—"}
              count={bucket ? bucketText(bucket) : " "}
              onClick={() => setFilter((current) => (current === option.id ? null : option.id))}
            />
          );
        })}
      </div>

      <div className={CARD}>
        <div data-tour="barra" className="flex flex-wrap items-center gap-2 px-4 py-4">
          {data && (
            <PeriodPicker
              label={viewLabel}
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
          {filter && (
            <Button variant="ghost" size="sm" onClick={() => setFilter(null)}>
              Limpar filtro
            </Button>
          )}
        </div>

        {!data ? (
          !error && (
            <div className="flex justify-center p-8">
              <Spinner aria-label="Carregando" className="size-6 text-brand-cinza-escuro/70" />
            </div>
          )
        ) : days.length ? (
          <Table data-tour="lista">
            <TableHeader>
              <TableRow>
                <SortHead label="Lançamento" column="dueDate" sort={sort} onSort={changeSort} />
                <SortHead label="Projeto" column="project" sort={sort} onSort={changeSort} />
                <SortHead label="Pessoas" column="people" sort={sort} onSort={changeSort} numeric />
                <SortHead label="Valor" column="amount" sort={sort} onSort={changeSort} numeric />
                <SortHead label="A pagar" column="pending" sort={sort} onSort={changeSort} numeric />
                <SortHead label="Situação" column="situation" sort={sort} onSort={changeSort} />
                <TableHead className={TH} />
              </TableRow>
            </TableHeader>
            <TableBody>
              {listed.flatMap(({ row, late }) => [
                <TableRow key={row.id}>
                  <TableCell className={cn(TD, "whitespace-normal pl-3")}>
                    <span className="flex items-center gap-1.5">
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={opened[row.id] ? "Esconder as pessoas" : "Mostrar as pessoas"}
                        aria-expanded={Boolean(opened[row.id])}
                        disabled={loadingRow === row.id}
                        onClick={() => void togglePeople(row.id)}
                      >
                        {loadingRow === row.id ? (
                          <Spinner aria-label="Carregando as pessoas" className="size-4" />
                        ) : (
                          <ChevronDown size={16} className={cn("transition-transform", opened[row.id] && "rotate-180")} />
                        )}
                      </Button>
                      {/* a data na frente do nome: com vários incentivos, cada linha diz o seu vencimento */}
                      <span
                        className={cn(
                          "whitespace-nowrap font-medium tabular-nums",
                          late ? "text-[#b91c1c]" : "text-brand-cinza-escuro"
                        )}
                      >
                        {formatDate(row.dueDate)}
                      </span>
                      {row.description}
                    </span>
                  </TableCell>
                  <TableCell className={cn(TD, "whitespace-nowrap")}>
                    {row.projectCodes.map((code) => `PRJ-${code}`).join(", ") || "—"}
                  </TableCell>
                  <TableCell className={cn(TD, NUM)}>{row.people}</TableCell>
                  <TableCell className={cn(TD, NUM)}>{brl(row.amount)}</TableCell>
                  <TableCell className={cn(TD, NUM, "font-semibold")}>{brl(row.pending)}</TableCell>
                  <TableCell className={TD}>
                    <SituationTag situation={row.situation} />
                  </TableCell>
                  <TableCell className={cn(TD, "text-right")}>
                    <Button asChild variant="ghost" size="sm">
                      <Link href={`/contas-a-pagar?conta=${row.id}`}>
                        Abrir
                        <ArrowUpRight size={14} aria-hidden />
                      </Link>
                    </Button>
                  </TableCell>
                </TableRow>,
                opened[row.id] && (
                  <TableRow key={`${row.id}-pessoas`} className="hover:bg-transparent">
                    <TableCell colSpan={7} className="bg-brand-azul-deep/[0.03] px-6 py-4 whitespace-normal">
                      <IncentiveActions
                        row={row}
                        payable={opened[row.id]}
                        onChanged={(next) => setOpened((current) => ({ ...current, [row.id]: next }))}
                      />
                      <ItemsPanel payable={opened[row.id]} />
                    </TableCell>
                  </TableRow>
                ),
              ])}
            </TableBody>
          </Table>
        ) : (
          <p className="px-5 py-8 text-center text-sm text-muted-foreground">
            {filter
              ? "Nenhum incentivo nessa situação no período."
              : mode === "tudo"
                ? "Nenhum incentivo lançado ainda. Use Carregar incentivos para trazer os de um projeto."
                : `Nenhum incentivo com vencimento em ${periodLabel(mode, data.rangeStart ?? data.today)}. Veja outro período no seletor acima.`}
          </p>
        )}
      </div>

      {importing && reference && data && (
        <ImportDialog
          kind="incentivos"
          reference={reference}
          today={data.today}
          onClose={() => setImporting(false)}
          onDone={(result) => {
            setImporting(false);
            toast.success(
              `${plural(result.count, "lançamento criado", "lançamentos criados")}, ${plural(result.items, "item", "itens")}, ${brl(result.total)}.`
            );
            // Mostra o que acabou de entrar, em qualquer data
            setFilter(null);
            if (mode === "tudo") void load();
            else setMode("tudo");
          }}
        />
      )}
    </main>
  );
}
