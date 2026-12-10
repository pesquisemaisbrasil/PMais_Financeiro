"use client";

import { CheckCheck, FileUp, Landmark } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ReasonDialog } from "@/components/ReasonDialog";
import { useScreenSearchParams } from "@/components/ScreenTabs";
import { SortHead } from "@/components/RecordParts";
import { CARD, ErrorBox, Field, NUM, PageHeader, TD, Tag } from "@/components/finance";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError, listRecords } from "@/lib/api";
import {
  DEFAULT_TRANSACTION_SORT,
  PAGE_SIZE,
  acceptSuggestions,
  bankAccountLabel,
  bankLine,
  importedText,
  lastStatementDay,
  lineBadge,
  listStatements,
  listStrongSuggestions,
  listTransactions,
  undoReconciliation,
  type LineSituation,
  type StatementRow,
  type StrongSuggestion,
  type Transaction,
  type TransactionList,
  type TransactionSort,
} from "@/lib/bank";
import { todayInSaoPaulo } from "@/lib/cashFlow";
import {
  brl,
  formatDate,
  formatDateTime,
  monthRange,
  periodRange,
  plural,
  shiftRef,
  type PeriodMode,
  type RecordRow,
} from "@/lib/payables";
import { arrange, nextSort, type SortState } from "@/lib/sort";
import { cn } from "@/lib/utils";
import { AcceptDialog } from "./accept-dialog";
import { BalanceView } from "./balance-view";
import { ClosingView } from "./closing-view";
import { DifferenceView } from "./difference-view";
import { ImportStatementDialog } from "./import-statement-dialog";
import { LinePanel } from "./line-panel";
import { MonthNav } from "./month-nav";
import { PeriodBar } from "./period-bar";

const VIEWS = ["conciliacao", "diferenca", "saldo", "fechamento"] as const;
type View = (typeof VIEWS)[number];
type HistoryColumn = "filename" | "periodStart" | "newLines" | "duplicateLines" | "importedBy" | "createdAt";

function historyValue(row: StatementRow, column: HistoryColumn): string | number | null {
  return row[column];
}

function Tile({ label, value, tone }: { label: string; value: string; tone?: "verde" | "vermelho" }) {
  return (
    <div className="rounded-2xl border border-border bg-card px-4 py-3">
      <span className="block text-xs text-muted-foreground">{label}</span>
      <span
        className={cn(
          "block text-lg font-semibold tabular-nums text-brand-cinza-escuro",
          tone === "verde" && "text-[#047857]",
          tone === "vermelho" && "text-[#b91c1c]"
        )}
      >
        {value}
      </span>
    </div>
  );
}

export default function BankReconciliationPage() {
  const [accounts, setAccounts] = useState<RecordRow[] | null>(null);
  const [accountId, setAccountId] = useState<number | null>(null);
  // O período como em Contas a pagar e a receber (02/12). Abre em Tudo, como antes; Dia, Semana, Mês e
  // Ano partem do último dia do extrato importado da conta (sem extrato, de hoje) até a pessoa andar.
  const [mode, setMode] = useState<PeriodMode>("tudo");
  const [ref, setRef] = useState<string | null>(null);
  const [chosen, setChosen] = useState({ start: "", end: "" });
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [today] = useState(todayInSaoPaulo);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<TransactionList | null>(null);
  const [history, setHistory] = useState<StatementRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [situation, setSituation] = useState<LineSituation | null>(null);
  // a lista é paginada: quem ordena é o servidor (02/12, "as tabelas têm que sempre ter colunas ordenadas")
  const [sort, setSort] = useState<SortState<TransactionSort>>(DEFAULT_TRANSACTION_SORT);
  const [historySort, setHistorySort] = useState<SortState<HistoryColumn>>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [strong, setStrong] = useState<StrongSuggestion[]>([]);
  // as sugestões conferidas na janela: uma cópia, para a lista não mudar com a janela aberta
  const [accepting, setAccepting] = useState<StrongSuggestion[] | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [undoing, setUndoing] = useState<Transaction | null>(null);
  // A aba vem do endereço (?aba=): o "Extrato × despesas" do menu abre direto no Extrato × sistema (10/12)
  const router = useRouter();
  const params = useScreenSearchParams();
  const view = VIEWS.find((option) => option === params.get("aba")) ?? "conciliacao";
  function setView(next: View) {
    const query = new URLSearchParams(params);
    if (next === "conciliacao") query.delete("aba");
    else query.set("aba", next);
    const text = query.toString();
    router.replace(text ? `/conferencia-bancaria?${text}` : "/conferencia-bancaria", { scroll: false });
  }
  // Extrato × sistema, Saldo do mês e Fechamento abrem no mês do último extrato importado da conta (02/12:
  // abriam no mês de hoje, dezembro, e o extrato do Itaú ia até 30/11); sem extrato, no mês de hoje
  const [month, setMonth] = useState<string | null>(null);
  // a busca mais recente: a resposta de uma busca anterior (outro período, outra conta) que chega
  // depois é descartada, para a lista não mostrar as linhas de um filtro que já mudou
  const latest = useRef(0);
  const effectiveRef = ref ?? lastStatementDay(history) ?? today;
  const { start, end } = periodRange(mode, effectiveRef, chosen);
  const shownMonth = month ?? lastStatementDay(history)?.slice(0, 7) ?? today.slice(0, 7);

  const loadAccounts = useCallback(() => {
    setAccountsError(null);
    listRecords("bankAccounts").then(
      (rows) => {
        const active = rows.filter((row) => row.active);
        setAccounts(active);
        setAccountId((current) => current ?? active[0]?.id ?? null);
      },
      (err) => {
        setAccounts([]);
        setAccountsError(err instanceof ApiError ? err.message : "Não foi possível carregar as contas bancárias");
      }
    );
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca das contas ao abrir a tela
    loadAccounts();
  }, [loadAccounts]);

  const load = useCallback(async () => {
    if (accountId === null) return;
    const mine = ++latest.current;
    setError(null);
    // As sugestões em lote vêm à parte: a lista não espera por elas (02/12, extrato do Itaú com
    // 5.178 linhas: a lista ficava vazia esperando). Sem elas a tela continua, só o botão não aparece.
    listStrongSuggestions(accountId, { start, end }).then(
      (safe) => {
        if (mine === latest.current) setStrong(safe);
      },
      () => {
        if (mine === latest.current) setStrong([]);
      }
    );
    try {
      const [transactions, statements] = await Promise.all([
        listTransactions(accountId, { start, end, page, situation, sort }),
        listStatements(accountId),
      ]);
      if (mine !== latest.current) return;
      const lastPage = Math.max(1, Math.ceil(transactions.total / PAGE_SIZE));
      if (page > lastPage) {
        setPage(lastPage); // a última linha da página saiu da lista: busca de novo na página que existe
        return;
      }
      setData(transactions);
      setHistory(statements);
    } catch (err) {
      if (mine !== latest.current) return;
      setData(null);
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar o extrato");
    }
  }, [accountId, start, end, page, situation, sort]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da tela quando a conta, o período ou a página muda
    void load();
  }, [load]);

  // no celular o painel fica acima da lista: a tela vai até ele
  useEffect(() => {
    if (selectedId !== null) panel.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  function changeMode(next: PeriodMode) {
    // O período livre começa no mês que estava à vista, e a pessoa ajusta as duas datas.
    if (next === "periodo" && !chosen.start) setChosen(monthRange(effectiveRef));
    setMode(next);
    setPage(1);
    if (next === "periodo") setCalendarOpen(true);
  }

  /** As setas: um dia, uma semana, um mês ou um ano para trás ou para a frente. */
  function shiftPeriod(step: -1 | 1) {
    const next = shiftRef(mode, effectiveRef, step);
    if (!next) return;
    setRef(next);
    setPage(1);
  }

  /** O calendário: um dia só vira a visão Dia; duas datas, o Período. */
  function applyDates(from: string, to: string) {
    if (from === to) {
      setMode("dia");
      setRef(from);
    } else {
      setMode("periodo");
      setChosen({ start: from, end: to });
    }
    setPage(1);
  }

  function changeHistorySort(column: HistoryColumn) {
    setHistorySort((current) => nextSort(current, column));
  }

  function changeSort(column: TransactionSort) {
    setSort((current) => nextSort(current, column));
    setPage(1);
  }

  const account = accounts?.find((row) => row.id === accountId) ?? null;
  // a linha que saiu da lista (conciliada com o filtro de pendentes, por exemplo) fecha o painel
  const selected = data?.items.find((row) => row.id === selectedId) ?? null;
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      <PageHeader
        section="Financeiro"
        title="Conferência bancária"
        icon={Landmark}
        subtitle="Importe o extrato do banco, confira cada linha com o sistema, veja a diferença e o saldo do mês e feche o mês para a contabilidade."
        actions={
          <Button onClick={() => setImporting(true)} disabled={!account}>
            <FileUp size={16} />
            Importar extrato
          </Button>
        }
      />

      {(accountsError ?? error) && (
        <div className="mb-4">
          <ErrorBox message={accountsError ?? error ?? ""} onRetry={accountsError ? loadAccounts : load} />
        </div>
      )}

      <div data-tour="abas" className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Tabs value={view} onValueChange={(next) => setView(next as View)}>
          <TabsList className="h-auto flex-wrap justify-start">
            <TabsTrigger value="conciliacao">
              Conferência{data && data.counts.pending ? ` ${data.counts.pending}` : ""}
            </TabsTrigger>
            <TabsTrigger value="diferenca">Extrato × sistema</TabsTrigger>
            <TabsTrigger value="saldo">Saldo do mês</TabsTrigger>
            <TabsTrigger value="fechamento">Fechamento</TabsTrigger>
          </TabsList>
        </Tabs>
        {view !== "conciliacao" && <MonthNav month={shownMonth} onChange={setMonth} />}
      </div>

      {view === "saldo" && <BalanceView month={shownMonth} />}
      {view === "fechamento" && <ClosingView month={shownMonth} />}

      {(view === "conciliacao" || view === "diferenca") &&
        (accounts === null ? (
        <div className="flex justify-center p-8">
          <Spinner aria-label="Carregando" className="size-6 text-brand-cinza-escuro/70" />
        </div>
      ) : accountsError ? null : !accounts.length ? (
        <div className={cn(CARD, "px-5 py-8 text-center text-sm text-muted-foreground")}>
          Nenhuma conta bancária ativa.{" "}
          <Link className="font-semibold text-brand-azul-deep underline" href="/cadastros?aba=bankAccounts">
            Cadastre uma conta
          </Link>{" "}
          para importar o extrato.
        </div>
      ) : (
        <>
          <div data-tour="conta" className="mb-4 flex flex-wrap items-end gap-3">
            <Field label="Conta bancária" id="conta-extrato">
              <Select
                value={accountId === null ? undefined : String(accountId)}
                onValueChange={(next) => {
                  setAccountId(Number(next));
                  setData(null);
                  setHistory([]);
                  setStrong([]);
                  setRef(null);
                  setMonth(null);
                  setSelectedId(null);
                  setSituation(null);
                  setPage(1);
                }}
              >
                <SelectTrigger id="conta-extrato" className="w-full bg-card sm:w-[320px]">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {accounts.map((row) => (
                    <SelectItem key={row.id} value={String(row.id)}>
                      {bankAccountLabel(row)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            {account && <p className="pb-2 text-xs text-muted-foreground">{bankLine(account)}</p>}
          </div>

          {view === "diferenca" && accountId !== null ? (
            <DifferenceView accountId={accountId} month={shownMonth} />
          ) : (
            <>
          <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Tile label="Linhas no período" value={data ? String(data.total) : "—"} />
            <Tile label="Entradas" value={data ? brl(data.income) : "—"} tone="verde" />
            <Tile label="Saídas" value={data ? brl(data.expense) : "—"} tone="vermelho" />
          </div>

          <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
          <div data-tour="extrato" className={CARD}>
            <div className="px-4 py-4">
              <PeriodBar
                mode={mode}
                start={start}
                end={end}
                today={today}
                calendarOpen={calendarOpen}
                onCalendarOpenChange={setCalendarOpen}
                onModeChange={changeMode}
                onShift={shiftPeriod}
                onApply={applyDates}
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 px-4 pb-3">
            {data && (
              <Tabs
                value={situation ?? "todas"}
                onValueChange={(next) => {
                  setSituation(next === "todas" ? null : (next as LineSituation));
                  setPage(1);
                }}
              >
                <TabsList className="h-auto flex-wrap justify-start">
                  <TabsTrigger value="todas">
                    Todas {data.counts.pending + data.counts.reconciled + data.counts.exceptions}
                  </TabsTrigger>
                  <TabsTrigger value="pendente">Pendentes {data.counts.pending}</TabsTrigger>
                  <TabsTrigger value="conciliada">Conciliadas {data.counts.reconciled}</TabsTrigger>
                  <TabsTrigger value="excecao">Exceções {data.counts.exceptions}</TabsTrigger>
                </TabsList>
              </Tabs>
            )}
            {strong.length > 0 && (
              <Button variant="outline" size="sm" onClick={() => setAccepting(strong)}>
                <CheckCheck size={14} aria-hidden />
                Aceitar {plural(strong.length, "sugestão", "sugestões")}
              </Button>
            )}
            </div>

            {!data ? (
              !error && (
                <div className="flex justify-center p-8">
                  <Spinner aria-label="Carregando o extrato" className="size-6 text-brand-cinza-escuro/70" />
                </div>
              )
            ) : data.items.length ? (
              <>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <SortHead label="Data" column="data" sort={sort} onSort={changeSort} />
                      <SortHead label="Descrição" column="descricao" sort={sort} onSort={changeSort} />
                      <SortHead label="Valor" column="valor" sort={sort} onSort={changeSort} numeric />
                      <SortHead label="Situação" column="situacao" sort={sort} onSort={changeSort} />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.items.map((line) => {
                      const badge = lineBadge(line);
                      const done = line.reconciliation;
                      const open = line.id === selectedId;
                      return (
                        <TableRow
                          key={line.id}
                          className="cursor-pointer"
                          data-state={open ? "selected" : undefined}
                          onClick={() => setSelectedId(line.id)}
                        >
                          <TableCell className={cn(TD, "whitespace-nowrap")}>{formatDate(line.postedOn)}</TableCell>
                          <TableCell className={cn(TD, "whitespace-normal")}>
                            {/* o clique no botão chega à linha, que abre o painel */}
                            <Button
                              variant="link"
                              aria-pressed={open}
                              className="h-auto justify-start whitespace-normal p-0 text-left text-[13px] font-medium text-brand-cinza-escuro"
                            >
                              {line.description}
                            </Button>
                          </TableCell>
                          <TableCell className={cn(TD, NUM, Number(line.amount) < 0 && "text-[#b91c1c]")}>
                            {brl(line.amount)}
                          </TableCell>
                          <TableCell className={cn(TD, "whitespace-normal")}>
                            <Tag color={badge.color}>{badge.label}</Tag>
                            {done && (
                              <span className="mt-1 block text-xs text-muted-foreground">
                                {done.label}
                                {done.classificationLabel ? ` · ${done.classificationLabel}` : ""}
                                {done.nfNumber ? ` · NF ${done.nfNumber}` : ""}
                              </span>
                            )}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
                <div className="flex items-center justify-between gap-3 px-4 py-3 text-xs text-muted-foreground">
                  <span>
                    {plural(data.total, "linha", "linhas")} · página {data.page} de {pages}
                  </span>
                  <span className="flex gap-2">
                    <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((current) => current - 1)}>
                      Anterior
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page >= pages}
                      onClick={() => setPage((current) => current + 1)}
                    >
                      Próxima
                    </Button>
                  </span>
                </div>
              </>
            ) : (
              <p className="px-5 py-8 text-center text-sm text-muted-foreground">
                {situation
                  ? "Nenhuma linha nessa situação."
                  : start || end
                    ? "Nenhuma linha do extrato nesse período."
                    : "Nenhum extrato importado nesta conta ainda. Use Importar extrato."}
              </p>
            )}
          </div>

          {/* parado abaixo da faixa das abas (69px), com rolagem própria: o botão não some numa lista longa */}
          <div
            ref={panel}
            data-tour="linha"
            className={cn(
              "scroll-mt-[calc(var(--faixa,0px)+77px)] lg:sticky lg:top-[calc(var(--faixa,0px)+77px)] lg:max-h-[calc(100vh-var(--faixa,0px)-85px)] lg:overflow-y-auto",
              selected ? "order-first lg:order-none" : "hidden lg:block"
            )}
          >
            {selected ? (
              <LinePanel
                key={`${selected.id}-${selected.reconciliation ? "feita" : "pendente"}`}
                line={selected}
                onClose={() => setSelectedId(null)}
                onUndo={() => setUndoing(selected)}
                onDone={(message) => {
                  toast.success(message);
                  void load();
                }}
              />
            ) : (
              <div className={cn(CARD, "px-4 py-5 text-sm text-muted-foreground")}>
                <p className="mb-2 font-semibold text-brand-cinza-escuro">No sistema</p>
                <p>Clique numa linha do extrato para ver a origem dela: conciliar, marcar exceção ou desfazer.</p>
                <ul className="mt-3 flex flex-col gap-2 text-xs">
                  <li>
                    <Tag color="roxo">Sugestão</Tag> há um lançamento provável
                  </li>
                  <li>
                    <Tag color="cinza">Sem par</Tag> nenhuma conta paga nesta conta bancária com esse valor, até 3 dias
                  </li>
                  <li>
                    <Tag color="ambar">Exceção</Tag> resolvida com um motivo
                  </li>
                </ul>
              </div>
            )}
          </div>
          </div>

          {history.length > 0 && (
            <section className="mt-6" aria-label="Extratos importados">
              <h2 className="mb-2 text-sm font-semibold text-brand-cinza-escuro">Extratos importados</h2>
              <div className={CARD}>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <SortHead label="Arquivo" column="filename" sort={historySort} onSort={changeHistorySort} />
                      <SortHead label="Período" column="periodStart" sort={historySort} onSort={changeHistorySort} />
                      <SortHead label="Novas" column="newLines" sort={historySort} onSort={changeHistorySort} numeric />
                      <SortHead
                        label="Já estavam"
                        column="duplicateLines"
                        sort={historySort}
                        onSort={changeHistorySort}
                        numeric
                      />
                      <SortHead label="Importado por" column="importedBy" sort={historySort} onSort={changeHistorySort} />
                      <SortHead label="Quando" column="createdAt" sort={historySort} onSort={changeHistorySort} />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {arrange(history, historySort, historyValue).map((row) => (
                      <TableRow key={row.id}>
                        <TableCell className={TD}>{row.filename}</TableCell>
                        <TableCell className={cn(TD, "whitespace-nowrap")}>
                          {formatDate(row.periodStart)} a {formatDate(row.periodEnd)}
                        </TableCell>
                        <TableCell className={cn(TD, NUM)}>{row.newLines}</TableCell>
                        <TableCell className={cn(TD, NUM)}>{row.duplicateLines}</TableCell>
                        <TableCell className={TD}>{row.importedBy ?? "—"}</TableCell>
                        <TableCell className={cn(TD, "whitespace-nowrap")}>{formatDateTime(row.createdAt)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </section>
          )}
            </>
          )}
        </>
      ))}

      {accepting && accountId !== null && (
        <AcceptDialog
          items={accepting}
          onClose={() => {
            setAccepting(null);
            void load();
          }}
          onConfirm={async () => {
            const { accepted } = await acceptSuggestions(accountId, { start, end }, accepting);
            setAccepting(null);
            toast.success(plural(accepted, "linha conciliada.", "linhas conciliadas."));
            void load();
          }}
        />
      )}

      {undoing && (
        <ReasonDialog
          title="Desfazer a conciliação"
          description={`A linha "${undoing.description}" volta a ficar pendente. Quem desfez e o motivo ficam no histórico.`}
          confirm="Desfazer"
          destructive
          onClose={() => setUndoing(null)}
          onConfirm={async (why) => {
            await undoReconciliation(undoing.id, why);
            setUndoing(null);
            toast.success("Conciliação desfeita.");
            void load();
          }}
        />
      )}

      {importing && account && (
        <ImportStatementDialog
          accountId={account.id}
          accountName={bankAccountLabel(account)}
          onClose={() => setImporting(false)}
          onDone={(result) => {
            setImporting(false);
            toast.success(importedText(result));
            setPage(1);
            void load();
          }}
        />
      )}
    </main>
  );
}
