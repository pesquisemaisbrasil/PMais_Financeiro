"use client";

import { CheckCheck, FileUp, Landmark } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { DateInput } from "@/components/DateInput";
import { ReasonDialog } from "@/components/ReasonDialog";
import { CARD, ErrorBox, Field, NUM, PageHeader, TD, TH, Tag } from "@/components/finance";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError, listRecords } from "@/lib/api";
import { currentMonth } from "@/lib/bank-month";
import {
  PAGE_SIZE,
  acceptSuggestions,
  bankLine,
  importedText,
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
} from "@/lib/bank";
import { brl, formatDate, formatDateTime, plural, type RecordRow } from "@/lib/payables";
import { cn } from "@/lib/utils";
import { AcceptDialog } from "./accept-dialog";
import { BalanceView } from "./balance-view";
import { ClosingView } from "./closing-view";
import { DifferenceView } from "./difference-view";
import { ImportStatementDialog } from "./import-statement-dialog";
import { LinePanel } from "./line-panel";
import { MonthNav } from "./month-nav";

type View = "conciliacao" | "diferenca" | "saldo" | "fechamento";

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
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<TransactionList | null>(null);
  const [history, setHistory] = useState<StatementRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [situation, setSituation] = useState<LineSituation | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [strong, setStrong] = useState<StrongSuggestion[]>([]);
  // as sugestões conferidas na janela: uma cópia, para a lista não mudar com a janela aberta
  const [accepting, setAccepting] = useState<StrongSuggestion[] | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [undoing, setUndoing] = useState<Transaction | null>(null);
  const [view, setView] = useState<View>("conciliacao");
  const [month, setMonth] = useState(currentMonth);
  // a busca mais recente: a resposta de uma busca anterior (outro período, outra conta) que chega
  // depois é descartada, para a lista não mostrar as linhas de um filtro que já mudou
  const latest = useRef(0);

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
    try {
      const [transactions, statements, safe] = await Promise.all([
        listTransactions(accountId, { start, end, page, situation }),
        listStatements(accountId),
        // sem as sugestões em lote a tela continua: só o botão não aparece
        listStrongSuggestions(accountId, { start, end }).catch(() => []),
      ]);
      if (mine !== latest.current) return;
      const lastPage = Math.max(1, Math.ceil(transactions.total / PAGE_SIZE));
      if (page > lastPage) {
        setPage(lastPage); // a última linha da página saiu da lista: busca de novo na página que existe
        return;
      }
      setData(transactions);
      setHistory(statements);
      setStrong(safe);
    } catch (err) {
      if (mine !== latest.current) return;
      setData(null);
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar o extrato");
    }
  }, [accountId, start, end, page, situation]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da tela quando a conta, o período ou a página muda
    void load();
  }, [load]);

  // no celular o painel fica acima da lista: a tela vai até ele
  useEffect(() => {
    if (selectedId !== null) panel.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  const account = accounts?.find((row) => row.id === accountId) ?? null;
  // a linha que saiu da lista (conciliada com o filtro de pendentes, por exemplo) fecha o painel
  const selected = data?.items.find((row) => row.id === selectedId) ?? null;
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <main className="mx-auto w-full max-w-[1600px] px-6 pb-16 pt-8">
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
        {view !== "conciliacao" && <MonthNav month={month} onChange={setMonth} />}
      </div>

      {view === "saldo" && <BalanceView month={month} />}
      {view === "fechamento" && <ClosingView month={month} />}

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
                      {row.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            {account && <p className="pb-2 text-xs text-muted-foreground">{bankLine(account)}</p>}
          </div>

          {view === "diferenca" && accountId !== null ? (
            <DifferenceView accountId={accountId} month={month} />
          ) : (
            <>
          <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Tile label="Linhas no período" value={data ? String(data.total) : "—"} />
            <Tile label="Entradas" value={data ? brl(data.income) : "—"} tone="verde" />
            <Tile label="Saídas" value={data ? brl(data.expense) : "—"} tone="vermelho" />
          </div>

          <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
          <div data-tour="extrato" className={CARD}>
            <div className="flex flex-wrap items-end gap-3 px-4 py-4">
              <Field label="De" id="extrato-de">
                <DateInput
                  id="extrato-de"
                  value={start}
                  onChange={(event) => {
                    setStart(event.target.value);
                    setPage(1);
                  }}
                />
              </Field>
              <Field label="Até" id="extrato-ate">
                <DateInput
                  id="extrato-ate"
                  value={end}
                  onChange={(event) => {
                    setEnd(event.target.value);
                    setPage(1);
                  }}
                />
              </Field>
              {(start || end) && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setStart("");
                    setEnd("");
                    setPage(1);
                  }}
                >
                  Limpar período
                </Button>
              )}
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
                      <TableHead className={TH}>Data</TableHead>
                      <TableHead className={TH}>Descrição</TableHead>
                      <TableHead className={cn(TH, NUM)}>Valor</TableHead>
                      <TableHead className={TH}>Situação</TableHead>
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
                      <TableHead className={TH}>Arquivo</TableHead>
                      <TableHead className={TH}>Período</TableHead>
                      <TableHead className={cn(TH, NUM)}>Novas</TableHead>
                      <TableHead className={cn(TH, NUM)}>Já estavam</TableHead>
                      <TableHead className={TH}>Importado por</TableHead>
                      <TableHead className={TH}>Quando</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {history.map((row) => (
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
          accountName={account.name}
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
