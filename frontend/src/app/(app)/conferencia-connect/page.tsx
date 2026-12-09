"use client";

import { ChevronDown, ChevronLeft, ChevronRight, ClipboardCheck, type LucideIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { DetailGroup, DetailRow } from "@/components/DetailRows";
import { MultiSearchSelect } from "@/components/MultiSearchSelect";
import { PeriodPicker } from "@/components/PeriodPicker";
import { SortHead, useSort } from "@/components/RecordParts";
import { useScreenSearchParams } from "@/components/ScreenTabs";
import { CARD, ErrorBox, FormError, MONEY_COL, NUM, PageHeader, TD, TH, Tag } from "@/components/finance";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { screenAllowed } from "@/lib/access";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { todayInSaoPaulo } from "@/lib/cashFlow";
import {
  SITUATION_LABELS,
  approvalSummary,
  daySortValue,
  approveReview,
  documentLabel,
  filterReviews,
  getReview,
  groupByDay,
  groupByProject,
  listReviews,
  personName,
  personSortValue,
  projectOptions,
  projectSortValue,
  reviewKey,
  reviewSortValue,
  type DayColumn,
  type PersonColumn,
  type ProjectColumn,
  type ReviewColumn,
  type ReviewDetail,
  type ReviewList,
  type ReviewPerson,
  type ReviewSummary,
} from "@/lib/connect-review";
import { place } from "@/lib/nav";
import {
  SHIFT_LABELS,
  brl,
  formatCompetence,
  formatDate,
  monthRange,
  periodRange,
  plural,
  shiftRef,
  type PeriodMode,
} from "@/lib/payables";
import { arrange, type SortState } from "@/lib/sort";
import { remembered } from "@/lib/tabs";
import { cn } from "@/lib/utils";

const SITUATION_COLORS: Record<ReviewPerson["situation"], "azul" | "ambar" | "verde"> = {
  nova: "azul",
  mudou: "ambar",
  aprovada: "verde",
};

type GroupBy = "projeto" | "dia";

// os mesmos de Contas a pagar e a receber, que também abrem no dia de hoje; o aviso do Início abre em Tudo
const MODES: { id: PeriodMode; label: string }[] = [
  { id: "dia", label: "Dia" },
  { id: "semana", label: "Semana" },
  { id: "mes", label: "Mês" },
  { id: "ano", label: "Ano" },
  { id: "tudo", label: "Tudo" },
  { id: "periodo", label: "Período" },
];

function message(err: unknown): string {
  return err instanceof ApiError ? err.message : "Não foi possível falar com o servidor. Tente de novo.";
}

export default function ConnectReviewPage() {
  return (
    <Suspense>
      <ConnectReview />
    </Suspense>
  );
}

function ConnectReview() {
  const params = useScreenSearchParams();
  const [data, setData] = useState<ReviewList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<ReviewSummary | null>(null);
  // por projeto ou por dia (pedido do Bruno, 09/12), com os filtros de projeto e de período das outras telas
  const [groupBy, setGroupBy] = useState<GroupBy>("projeto");
  const [projectsFilter, setProjectsFilter] = useState("");
  const [mode, setMode] = useState<PeriodMode>(() => remembered(params.get("modo"), MODES) ?? "dia");
  const [ref, setRef] = useState(() => todayInSaoPaulo());
  const [chosen, setChosen] = useState({ start: "", end: "" });
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [projectSort, changeProjectSort] = useSort<ProjectColumn>();
  const [daySort, changeDaySort] = useSort<DayColumn>();
  // uma ordem só para os lançamentos de todos os grupos abertos
  const [sort, changeSort] = useSort<ReviewColumn>();
  // os grupos que a pessoa abriu ou fechou; sem clique, só um grupo sozinho na lista vem aberto
  const [opened, setOpened] = useState<Record<string, boolean>>({});

  const load = useCallback((isCurrent: () => boolean = () => true) => {
    listReviews().then(
      (list) => {
        if (!isCurrent()) return;
        setError(null);
        setData(list);
      },
      (err) => isCurrent() && setError(message(err))
    );
  }, []);

  useEffect(() => {
    let current = true;
    load(() => current);
    return () => {
      current = false;
    };
  }, [load]);

  function retry() {
    setError(null);
    setData(null);
    load();
  }

  // estável: a janela recarrega o lançamento só quando ele muda, não a cada volta da lista
  const close = useCallback(() => {
    setOpen(null);
    load();
  }, [load]);

  const rows = data?.items ?? [];
  const period = periodRange(mode, ref, chosen);
  const shownRows = filterReviews(rows, {
    projects: projectsFilter,
    start: period.start || null,
    end: period.end || null,
  });
  // o que espera em outras datas, com o mesmo filtro de projeto: o período nunca esconde sem avisar
  const outside = filterReviews(rows, { projects: projectsFilter, start: null, end: null }).length - shownRows.length;
  const shiftLabels = SHIFT_LABELS[mode];

  /** As setas ao lado da data: um dia, uma semana, um mês ou um ano para trás ou para a frente. */
  function shift(step: -1 | 1) {
    const next = shiftRef(mode, ref, step);
    if (next) setRef(next);
  }

  function changeMode(next: PeriodMode) {
    // o período livre começa no mês que estava à vista, e a pessoa ajusta as duas datas
    if (next === "periodo" && !chosen.start) setChosen(monthRange(ref));
    setMode(next);
    if (next === "periodo") setCalendarOpen(true);
  }

  function applyDates(start: string, end: string) {
    if (start === end) {
      setMode("dia");
      setRef(start);
    } else {
      setMode("periodo");
      setChosen({ start, end });
    }
  }

  const projects = groupByProject(shownRows);
  const days = groupByDay(shownRows);
  const groups = groupBy === "projeto" ? projects.length : days.length;
  const isOpen = (key: string) => opened[key] ?? groups === 1;
  function toggle(key: string) {
    setOpened((current) => ({ ...current, [key]: !(current[key] ?? groups === 1) }));
  }

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      <PageHeader
        {...place("/conferencia-connect")}
        icon={ClipboardCheck}
        subtitle="Os lançamentos dos entrevistadores que chegam do P+ Connect esperam aqui, por projeto ou por dia de pagamento. Abra o grupo, confira as pessoas e os valores de cada lançamento e aprove o lançamento inteiro: só o aprovado entra em Contas a pagar. Se algo estiver errado, fale com a supervisão do projeto. A correção feita no Connect aparece aqui sozinha."
      />
      {error && <ErrorBox message={error} onRetry={retry} />}
      {!error && data === null && <Skeleton className="h-32 w-full rounded-2xl" />}
      {data && !data.ready && (
        <div data-tour="lista" className={`${CARD} px-6 py-10 text-center text-sm text-muted-foreground`}>
          A folha do P+ Connect ainda não está ligada: nenhum lançamento chega para conferir. Fale com o administrador.
        </div>
      )}
      {data?.ready && !rows.length && (
        <div data-tour="lista" className={`${CARD} px-6 py-10 text-center text-sm text-muted-foreground`}>
          Nenhum lançamento esperando aprovação. Os novos do P+ Connect aparecem aqui sozinhos.
        </div>
      )}
      {data?.ready && rows.length > 0 && (
        <div data-tour="lista" className={CARD}>
          <div className="flex flex-wrap items-center gap-2 px-4 py-4">
            {shiftLabels && <ShiftButton icon={ChevronLeft} label={shiftLabels[0]} onClick={() => shift(-1)} />}
            <PeriodPicker
              label={period.start ? `${formatDate(period.start)} até ${formatDate(period.end)}` : "Todo o período"}
              start={period.start || null}
              end={period.end || null}
              today={todayInSaoPaulo()}
              open={calendarOpen}
              onOpenChange={setCalendarOpen}
              onApply={applyDates}
            />
            {shiftLabels && <ShiftButton icon={ChevronRight} label={shiftLabels[1]} onClick={() => shift(1)} />}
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
            <Select value={groupBy} onValueChange={(next) => setGroupBy(next as GroupBy)}>
              <SelectTrigger className="w-[150px] bg-card" aria-label="Agrupar por">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="projeto">Por projeto</SelectItem>
                <SelectItem value="dia">Por dia</SelectItem>
              </SelectContent>
            </Select>
            <MultiSearchSelect
              ariaLabel="Projeto"
              allLabel="Todos os projetos"
              value={projectsFilter}
              options={projectOptions(rows)}
              onChange={setProjectsFilter}
              className="h-9 w-[280px] bg-card text-[13px] text-foreground"
            />
            {projectsFilter !== "" && (
              <Button variant="ghost" size="sm" onClick={() => setProjectsFilter("")}>
                Limpar filtros
              </Button>
            )}
          </div>
          {outside > 0 && (
            <p className="flex flex-wrap items-center gap-x-2 border-t border-border/60 px-5 py-2.5 text-[13px] text-muted-foreground">
              {outside === 1
                ? "Mais 1 lançamento espera aprovação fora deste período."
                : `Mais ${outside} lançamentos esperam aprovação fora deste período.`}
              <Button variant="link" size="sm" className="h-auto p-0" onClick={() => setMode("tudo")}>
                Ver todas as datas
              </Button>
            </p>
          )}

          {!shownRows.length ? (
            <p className="border-t border-border/60 px-5 py-8 text-center text-sm text-muted-foreground">
              Nenhum lançamento esperando aprovação com esses filtros.
            </p>
          ) : groupBy === "projeto" ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <SortHead label="Projeto" column="project" sort={projectSort} onSort={changeProjectSort} />
                  <SortHead label="Lançamentos" column="launches" sort={projectSort} onSort={changeProjectSort} numeric />
                  <SortHead label="Pagar em" column="dueOn" sort={projectSort} onSort={changeProjectSort} />
                  <SortHead label="Entrevistas" column="interviews" sort={projectSort} onSort={changeProjectSort} numeric />
                  <SortHead label="Situação" column="situation" sort={projectSort} onSort={changeProjectSort} />
                  <SortHead label="Esperando" column="pending" sort={projectSort} onSort={changeProjectSort} numeric className={MONEY_COL} />
                  <SortHead label="Total" column="amount" sort={projectSort} onSort={changeProjectSort} numeric className={MONEY_COL} />
                </TableRow>
              </TableHeader>
              <TableBody>
                {arrange(projects, projectSort, projectSortValue).flatMap((project) => {
                  const key = `projeto-${project.connectProjectId}`;
                  const shown = isOpen(key);
                  const name = `${project.projectCode} ${project.projectTitle}`;
                  return [
                    <TableRow key={key} className="cursor-pointer" onClick={() => toggle(key)}>
                      <TableCell className={cn(TD, "whitespace-normal pl-3")}>
                        <GroupToggle shown={shown} name={name} onToggle={() => toggle(key)}>
                          <span className="font-medium text-brand-cinza-escuro">{name}</span>
                          {project.companyName && (
                            <span className="block text-xs text-muted-foreground">{project.companyName}</span>
                          )}
                        </GroupToggle>
                      </TableCell>
                      <TableCell className={cn(TD, NUM)}>{project.launches.length}</TableCell>
                      <TableCell className={cn(TD, "whitespace-nowrap")}>
                        {project.firstDueOn === project.lastDueOn
                          ? formatDate(project.firstDueOn)
                          : `${formatDate(project.firstDueOn)} a ${formatDate(project.lastDueOn)}`}
                      </TableCell>
                      <TableCell className={cn(TD, NUM)}>
                        <Interviews interviews={project.interviews} advances={project.advances} />
                      </TableCell>
                      <TableCell className={TD}>
                        <GroupSituation fresh={project.fresh} changed={project.changed} blocked={project.blocked} />
                      </TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(project.pendingAmount)}</TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(project.amount)}</TableCell>
                    </TableRow>,
                    shown && (
                      <GroupPanel key={`${key}-lancamentos`}>
                        <LaunchTable
                          label={`Lançamentos de ${name}`}
                          launches={project.launches}
                          withDue
                          sort={sort}
                          onSort={changeSort}
                          onOpen={setOpen}
                        />
                      </GroupPanel>
                    ),
                  ];
                })}
              </TableBody>
            </Table>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <SortHead label="Pagar em" column="dueOn" sort={daySort} onSort={changeDaySort} />
                  <SortHead label="Lançamentos" column="launches" sort={daySort} onSort={changeDaySort} numeric />
                  <SortHead label="Pessoas" column="people" sort={daySort} onSort={changeDaySort} numeric />
                  <SortHead label="Entrevistas" column="interviews" sort={daySort} onSort={changeDaySort} numeric />
                  <SortHead label="Situação" column="situation" sort={daySort} onSort={changeDaySort} />
                  <SortHead label="Esperando" column="pending" sort={daySort} onSort={changeDaySort} numeric className={MONEY_COL} />
                  <SortHead label="Total" column="amount" sort={daySort} onSort={changeDaySort} numeric className={MONEY_COL} />
                </TableRow>
              </TableHeader>
              <TableBody>
                {arrange(days, daySort, daySortValue).flatMap((day) => {
                  const key = `dia-${day.dueOn}`;
                  const shown = isOpen(key);
                  const name = formatDate(day.dueOn);
                  return [
                    <TableRow key={key} className="cursor-pointer" onClick={() => toggle(key)}>
                      <TableCell className={cn(TD, "whitespace-nowrap pl-3")}>
                        <GroupToggle shown={shown} name={name} onToggle={() => toggle(key)}>
                          <span className="font-medium tabular-nums text-brand-cinza-escuro">{name}</span>
                        </GroupToggle>
                      </TableCell>
                      <TableCell className={cn(TD, NUM)}>{day.launches.length}</TableCell>
                      <TableCell className={cn(TD, NUM)}>{day.people}</TableCell>
                      <TableCell className={cn(TD, NUM)}>
                        <Interviews interviews={day.interviews} advances={day.advances} />
                      </TableCell>
                      <TableCell className={TD}>
                        <GroupSituation fresh={day.fresh} changed={day.changed} blocked={day.blocked} />
                      </TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(day.pendingAmount)}</TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(day.amount)}</TableCell>
                    </TableRow>,
                    shown && (
                      <GroupPanel key={`${key}-lancamentos`}>
                        <LaunchTable
                          label={`Lançamentos para ${name}`}
                          launches={day.launches}
                          sort={sort}
                          onSort={changeSort}
                          onOpen={setOpen}
                        />
                      </GroupPanel>
                    ),
                  ];
                })}
              </TableBody>
            </Table>
          )}
        </div>
      )}

      {open && <ReviewDialog row={open} onClose={close} />}
    </main>
  );
}

/** As setas da data, como em Contas a pagar: o nome aparece ao passar o mouse. */
function ShiftButton({ icon: Icon, label, onClick }: { icon: LucideIcon; label: string; onClick: () => void }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="outline" size="icon-sm" aria-label={label} onClick={onClick}>
          <Icon size={16} />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

/** A seta que abre e fecha o grupo, com o nome dele ao lado. */
function GroupToggle({
  shown,
  name,
  onToggle,
  children,
}: {
  shown: boolean;
  name: string;
  onToggle: () => void;
  children: ReactNode;
}) {
  return (
    <span className="flex items-start gap-1.5">
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label={shown ? `Esconder os lançamentos de ${name}` : `Mostrar os lançamentos de ${name}`}
        aria-expanded={shown}
        onClick={(event) => {
          event.stopPropagation();
          onToggle();
        }}
      >
        <ChevronDown size={16} className={cn("transition-transform", shown && "rotate-180")} />
      </Button>
      <span className="pt-1">{children}</span>
    </span>
  );
}

function GroupPanel({ children }: { children: ReactNode }) {
  return (
    <TableRow className="hover:bg-transparent">
      <TableCell colSpan={7} className="whitespace-normal bg-brand-azul-deep/[0.03] px-6 py-4">
        <div className="overflow-x-auto rounded-xl border border-border bg-card">{children}</div>
      </TableCell>
    </TableRow>
  );
}

function Interviews({ interviews, advances }: { interviews: number; advances: number }) {
  return (
    <>
      {interviews}
      {advances > 0 && (
        <span className="block text-xs text-muted-foreground">+ {plural(advances, "adiantamento", "adiantamentos")}</span>
      )}
    </>
  );
}

/** O que precisa de atenção no grupo: quantos lançamentos são novos, mudaram ou não dá para aprovar. */
function GroupSituation({ fresh, changed, blocked }: { fresh: number; changed: number; blocked: number }) {
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {fresh > 0 && <Tag color={SITUATION_COLORS.nova}>{plural(fresh, "novo", "novos")}</Tag>}
      {changed > 0 && <Tag color={SITUATION_COLORS.mudou}>{plural(changed, "mudou", "mudaram")}</Tag>}
      {blocked > 0 && <Tag color="vermelho">{blocked} não dá para aprovar</Tag>}
    </span>
  );
}

/** Os lançamentos de um grupo, cada um com a descrição da conta e o Conferir. */
function LaunchTable({
  label,
  launches,
  withDue = false,
  sort,
  onSort,
  onOpen,
}: {
  label: string;
  launches: ReviewSummary[];
  withDue?: boolean;
  sort: SortState<ReviewColumn>;
  onSort: (column: ReviewColumn) => void;
  onOpen: (row: ReviewSummary) => void;
}) {
  return (
    <Table aria-label={label}>
      <TableHeader>
        <TableRow>
          {withDue && <SortHead label="Pagar em" column="dueOn" sort={sort} onSort={onSort} />}
          <SortHead label="Descrição" column="description" sort={sort} onSort={onSort} />
          <SortHead label="Pessoas" column="people" sort={sort} onSort={onSort} numeric />
          <SortHead label="Entrevistas" column="interviews" sort={sort} onSort={onSort} numeric />
          <SortHead label="Situação" column="situation" sort={sort} onSort={onSort} />
          <SortHead label="Esperando" column="pending" sort={sort} onSort={onSort} numeric className={MONEY_COL} />
          <SortHead label="Total" column="amount" sort={sort} onSort={onSort} numeric className={MONEY_COL} />
          <TableHead className={TH}>
            <span className="sr-only">Ações</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {arrange(launches, sort, reviewSortValue).map((row) => (
          <TableRow key={reviewKey(row)} className="cursor-pointer" onClick={() => onOpen(row)}>
            {withDue && (
              <TableCell className={cn(TD, "whitespace-nowrap font-medium text-brand-cinza-escuro")}>
                {formatDate(row.dueOn)}
              </TableCell>
            )}
            <TableCell className={cn(TD, "whitespace-normal")}>
              {row.description}
              {!withDue && row.companyName && (
                <span className="block text-xs text-muted-foreground">{row.companyName}</span>
              )}
            </TableCell>
            <TableCell className={cn(TD, NUM)}>{row.people}</TableCell>
            <TableCell className={cn(TD, NUM)}>
              <Interviews interviews={row.interviews} advances={row.advances} />
            </TableCell>
            <TableCell className={TD}>
              <span className="flex flex-wrap items-center gap-1.5">
                <Tag color={SITUATION_COLORS[row.situation]}>{SITUATION_LABELS[row.situation]}</Tag>
                {/* o motivo aparece por escrito ao conferir */}
                {row.blocked && <Tag color="vermelho">Não dá para aprovar</Tag>}
              </span>
            </TableCell>
            <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(row.pendingAmount)}</TableCell>
            <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(row.amount)}</TableCell>
            <TableCell className={cn(TD, "text-right")}>
              <Button
                variant="outline"
                size="sm"
                aria-label={`Conferir o lançamento de ${row.projectCode} para ${formatDate(row.dueOn)}`}
                onClick={(event) => {
                  event.stopPropagation();
                  onOpen(row);
                }}
              >
                Conferir
              </Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function ReviewDialog({ row, onClose }: { row: ReviewSummary; onClose: () => void }) {
  const router = useRouter();
  const { user } = useAuth();
  const [detail, setDetail] = useState<ReviewDetail | null>(null);
  const [loadError, setLoadError] = useState<{ text: string; retry: boolean } | null>(null);
  const [approveError, setApproveError] = useState<string | null>(null);
  // o lançamento mudou no Connect enquanto a janela estava aberta (outra aba, outra pessoa)
  const [changed, setChanged] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sort, changeSort] = useSort<PersonColumn>();
  // a impressão digital do que está na tela: um recarregamento com outra avisa
  const shown = useRef<string | null>(null);

  const gone = useCallback(
    (text: string) => {
      // já aprovado por outra pessoa, ou saiu da folha: a janela fecha e a lista se atualiza
      toast.info(text);
      onClose();
    },
    [onClose]
  );

  const load = useCallback(
    (isCurrent: () => boolean = () => true, afterRefusal = false) => {
      getReview(row.connectProjectId, row.dueOn).then(
        (found) => {
          if (!isCurrent()) return;
          setLoadError(null);
          if (shown.current !== null && shown.current !== found.fingerprint && !afterRefusal) setChanged(true);
          shown.current = found.fingerprint;
          setDetail(found);
        },
        (err) => {
          if (!isCurrent()) return;
          if (err instanceof ApiError && err.status === 404) {
            gone(err.message);
            return;
          }
          // a recusa da aprovação já disse o mesmo
          if (afterRefusal) setApproveError(null);
          // 409: o projeto deixou de estar pronto para a folha; tentar de novo não muda nada
          setLoadError({ text: message(err), retry: !(err instanceof ApiError && err.status === 409) });
        }
      );
    },
    [row.connectProjectId, row.dueOn, gone]
  );

  useEffect(() => {
    let current = true;
    load(() => current);
    return () => {
      current = false;
    };
  }, [load]);

  async function approve() {
    if (!detail) return;
    setBusy(true);
    setApproveError(null);
    try {
      const done = await approveReview(detail.connectProjectId, detail.dueOn, detail.fingerprint);
      setConfirming(false);
      const text = `Lançamento aprovado: ${plural(done.people, "pessoa", "pessoas")}, ${brl(done.amount)} em Contas a pagar.`;
      // quem não tem Contas a pagar liberada cairia em "Tela não liberada"
      if (user && screenAllowed(user, "/contas-a-pagar")) {
        toast.success(text, {
          action: { label: "Abrir a conta", onClick: () => router.push(`/contas-a-pagar?modo=tudo&conta=${done.payableId}`) },
        });
      } else {
        toast.success(text);
      }
      onClose();
    } catch (err) {
      setConfirming(false);
      if (err instanceof ApiError && err.status === 404) {
        gone(err.message);
        return;
      }
      setApproveError(message(err));
      // 409: o lançamento pode ter mudado; 503: o aviso de Connect fora do ar aparece e trava o botão
      if (err instanceof ApiError && (err.status === 409 || err.status === 503)) {
        setChanged(false);
        load(undefined, true);
      }
    } finally {
      setBusy(false);
    }
  }

  const title = `${row.projectCode} ${row.projectTitle}`;
  const canApprove = detail !== null && !loadError && detail.connectAvailable && !detail.blocked && !busy;
  return (
    <Dialog open onOpenChange={(next) => !next && !busy && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[860px]">
        <DialogHeader>
          <DialogTitle>Conferir lançamento · {title}</DialogTitle>
          <DialogDescription>
            Pagar em {formatDate(row.dueOn)}
            {detail ? ` · ${approvalSummary(detail)}` : ""}
            {row.companyName ? ` · ${row.companyName}` : ""}
          </DialogDescription>
        </DialogHeader>

        {loadError &&
          (loadError.retry ? (
            <ErrorBox message={loadError.text} onRetry={() => load()} />
          ) : (
            <Alert variant="destructive">
              <AlertDescription>{loadError.text}</AlertDescription>
            </Alert>
          ))}
        {!loadError && detail === null && <Skeleton className="h-40 w-full rounded-xl" />}
        {detail && (
          <div className="grid gap-4">
            {changed && (
              <Alert>
                <AlertDescription>
                  O lançamento mudou no P+ Connect enquanto a janela estava aberta: os valores abaixo já são os novos. Confira
                  de novo antes de aprovar.
                </AlertDescription>
              </Alert>
            )}
            {detail.situation === "mudou" && (
              <Alert>
                <AlertDescription>
                  {detail.payableId !== null
                    ? `Este lançamento já tem conta em Contas a pagar. O que mudou no P+ Connect (${brl(detail.pendingAmount)}) espera a sua aprovação; o resto continua na conta.`
                    : `Parte deste lançamento já foi aprovada antes e mudou no P+ Connect: ${brl(detail.pendingAmount)} esperam a sua aprovação. A conta entra (ou volta) em Contas a pagar com esta aprovação.`}
                </AlertDescription>
              </Alert>
            )}
            {!detail.connectAvailable && (
              <Alert>
                <AlertDescription className="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <span>
                    O P+ Connect não respondeu: os nomes, as notas e a supervisão aparecem quando ele voltar. Para aprovar, o
                    Connect precisa responder.
                  </span>
                  <Button variant="outline" size="sm" onClick={() => load(undefined, true)}>
                    Tentar de novo
                  </Button>
                </AlertDescription>
              </Alert>
            )}
            {detail.blocked && (
              <Alert variant="destructive">
                <AlertDescription>{detail.blocked}</AlertDescription>
              </Alert>
            )}

            <div className="rounded-xl border border-border px-4 py-3">
              <div className="mb-2 text-xs font-semibold uppercase tracking-[.05em] text-muted-foreground">
                {detail.payableId !== null ? "A conta em Contas a pagar" : "Entra em Contas a pagar como"}
              </div>
              <DetailGroup>
                <DetailRow label="Descrição">{detail.account.description}</DetailRow>
                <DetailRow label="Vencimento">{formatDate(detail.dueOn)}</DetailRow>
                <DetailRow label="Competência">{formatCompetence(detail.account.competence)}</DetailRow>
                <DetailRow label="Plano de contas">{detail.account.category}</DetailRow>
                <DetailRow label="Forma de pagamento">{detail.account.paymentMethod}</DetailRow>
                <DetailRow label="Unidade">{detail.account.unit}</DetailRow>
                <DetailRow label="Centro de custo">{detail.account.costCenter}</DetailRow>
                <DetailRow label="Empresa">{detail.companyName}</DetailRow>
              </DetailGroup>
            </div>

            <div className="rounded-xl border border-border px-4 py-3">
              <div className="mb-1 text-xs font-semibold uppercase tracking-[.05em] text-muted-foreground">Com quem falar</div>
              {detail.supervision ? (
                <div className="grid gap-1 text-[13px]">
                  {detail.supervision.coordinator && (
                    <span>
                      Coordenação: <strong>{detail.supervision.coordinator}</strong>
                    </span>
                  )}
                  {detail.supervision.supervisors.length ? (
                    <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      Supervisão:
                      {detail.supervision.supervisors.map((person, index) => (
                        <span key={index} className="inline-flex items-center gap-1.5">
                          <strong>{person.name}</strong>
                          {person.responsible && <Tag color="azul">Responsável</Tag>}
                        </span>
                      ))}
                    </span>
                  ) : (
                    <span className="text-muted-foreground">O P+ Connect não informou a supervisão deste projeto.</span>
                  )}
                </div>
              ) : (
                <p className="text-[13px] text-muted-foreground">
                  {!detail.teamAvailable || !detail.connectAvailable
                    ? "A supervisão não chegou do P+ Connect agora: abra o lançamento de novo daqui a pouco para ver com quem falar."
                    : "O P+ Connect não informou a equipe deste projeto."}
                </p>
              )}
            </div>

            <div className="overflow-x-auto rounded-xl border border-border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <SortHead label="Pessoa" column="name" sort={sort} onSort={changeSort} />
                    <SortHead label="Entrevistas" column="interviews" sort={sort} onSort={changeSort} numeric />
                    <SortHead label="Valor das entrevistas" column="interviewsAmount" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
                    <SortHead label="Adiantamento" column="advance" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
                    <SortHead label="Total" column="amount" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
                    <SortHead label="Nota" column="document" sort={sort} onSort={changeSort} />
                    <SortHead label="Situação" column="situation" sort={sort} onSort={changeSort} />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {arrange(detail.peopleLines, sort, personSortValue).map((person) => (
                    <TableRow key={person.interviewerId}>
                      <TableCell className={cn(TD, "font-medium text-brand-cinza-escuro")}>{personName(person)}</TableCell>
                      <TableCell className={cn(TD, NUM)}>{person.interviews}</TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(person.interviewsAmount)}</TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>
                        {Number(person.advanceAmount) > 0 ? brl(person.advanceAmount) : "—"}
                      </TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap font-medium")}>{brl(person.amount)}</TableCell>
                      <TableCell className={cn(TD, "whitespace-nowrap")}>{documentLabel(person)}</TableCell>
                      <TableCell className={TD}>
                        <Tag color={SITUATION_COLORS[person.situation]}>{SITUATION_LABELS[person.situation]}</Tag>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            {detail.heldAdvances > 0 && (
              <p className="text-xs text-muted-foreground">
                {detail.heldAdvances === 1
                  ? "1 adiantamento deste dia fica fora e espera: a pessoa ainda tem entrevista de antes do início da folha sem baixa no P+ Connect."
                  : `${detail.heldAdvances} adiantamentos deste dia ficam fora e esperam: as pessoas ainda têm entrevista de antes do início da folha sem baixa no P+ Connect.`}
              </p>
            )}
            <p className="text-xs text-muted-foreground">
              Os nomes e a supervisão vêm do P+ Connect agora e não ficam guardados aqui. Nada é escrito no Connect: se algo estiver
              errado, fale com a supervisão; a correção chega sozinha.
            </p>
          </div>
        )}
        <FormError message={approveError} />

        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={onClose}>
            Fechar
          </Button>
          <Button disabled={!canApprove} onClick={() => setConfirming(true)}>
            Aprovar lançamento
          </Button>
        </DialogFooter>
      </DialogContent>

      {confirming && detail && (
        <AlertDialog open onOpenChange={(next) => !next && !busy && setConfirming(false)}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Aprovar o lançamento?</AlertDialogTitle>
              <AlertDialogDescription>
                {title}, pagar em {formatDate(detail.dueOn)}: {approvalSummary(detail)}. Ele entra em Contas a pagar como conta Do
                Connect, com o seu nome no histórico. Se algo mudar no P+ Connect depois, o que mudou volta para esta conferência.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel disabled={busy}>Voltar</AlertDialogCancel>
              <Button disabled={busy} onClick={() => void approve()}>
                {busy && <Spinner />}
                Aprovar lançamento
              </Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </Dialog>
  );
}
