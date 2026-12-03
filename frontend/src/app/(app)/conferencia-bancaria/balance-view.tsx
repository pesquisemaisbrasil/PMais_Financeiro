"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { SortHead } from "@/components/RecordParts";
import { CARD, ErrorBox, MONEY_COL, NUM, TD } from "@/components/finance";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableFooter, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError } from "@/lib/api";
import { accountTypeLabel } from "@/lib/bank";
import { getBalances, monthLabel, type AccountBalance, type Balances } from "@/lib/bank-month";
import { brl } from "@/lib/payables";
import { arrange, nextSort, type SortState } from "@/lib/sort";
import { cn } from "@/lib/utils";

type Column = "conta" | "opening" | "income" | "expense" | "closing" | "bySystem" | "toCheck";
type Money = Exclude<Column, "conta">;

// As colunas de valor têm a mesma largura e ficam juntas; a da conta fica com o resto (02/12, Bruno:
// a tabela tem de seguir o padrão, e "A conferir" ficava solta na borda direita)
const MONEY: { column: Money; label: string }[] = [
  { column: "opening", label: "Saldo inicial" },
  { column: "income", label: "Entradas" },
  { column: "expense", label: "Saídas" },
  { column: "closing", label: "Saldo final (extrato)" },
  { column: "bySystem", label: "Saldo pelo sistema" },
  { column: "toCheck", label: "A conferir" },
];

function sortValue(account: AccountBalance, column: Column): string | number {
  return column === "conta" ? account.name : Number(account[column]);
}

/** Saldo do mês: por conta e consolidado, pelo extrato e pelo que já foi conferido no sistema. */
export function BalanceView({ month }: { month: string }) {
  const [data, setData] = useState<Balances | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState<SortState<Column>>(null);

  const latest = useRef(0);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    setError(null);
    setData(null);
    try {
      const result = await getBalances(month);
      if (mine === latest.current) setData(result);
    } catch (err) {
      if (mine !== latest.current) return;
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar o saldo");
    }
  }, [month]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da tela quando o mês muda
    void load();
  }, [load]);

  function changeSort(column: Column) {
    setSort((current) => nextSort(current, column));
  }

  if (error) return <ErrorBox message={error} onRetry={load} />;
  if (!data) {
    return (
      <div className="flex justify-center p-8">
        <Spinner aria-label="Carregando o saldo" className="size-6 text-brand-cinza-escuro/70" />
      </div>
    );
  }
  if (!data.accounts.length) {
    return (
      <div className={cn(CARD, "px-5 py-8 text-center text-sm text-muted-foreground")}>
        Nenhuma conta bancária cadastrada.
      </div>
    );
  }

  return (
    <div className={CARD}>
      <div className="px-4 pt-4">
        <h2 className="text-sm font-semibold text-brand-cinza-escuro">Saldo de {monthLabel(month)}</h2>
        <p className="text-xs text-muted-foreground">
          Por conta e consolidado. &quot;Pelo sistema&quot; soma só as linhas já conferidas, e &quot;A conferir&quot; é a diferença
          para o saldo do extrato.
        </p>
      </div>
      <Table>
        <TableHeader>
          <TableRow>
            <SortHead label="Conta" column="conta" sort={sort} onSort={changeSort} className="w-full" />
            {MONEY.map(({ column, label }) => (
              <SortHead
                key={column}
                label={label}
                column={column}
                sort={sort}
                onSort={changeSort}
                numeric
                className={MONEY_COL}
              />
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {arrange(data.accounts, sort, sortValue).map((account) => {
            const pending = Number(account.toCheck) !== 0;
            return (
              <TableRow key={account.id}>
                <TableCell className={cn(TD, "whitespace-normal")}>
                  <span className="block font-medium text-brand-cinza-escuro">{account.name}</span>
                  <span className="block text-xs text-muted-foreground">
                    {account.company} · {accountTypeLabel(account.accountType)}
                    {account.imported ? "" : " · extrato não importado"}
                  </span>
                </TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(account.opening)}</TableCell>
                <TableCell className={cn(TD, NUM, "text-[#047857]")}>{brl(account.income)}</TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(account.expense)}</TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(account.closing)}</TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(account.bySystem)}</TableCell>
                <TableCell className={cn(TD, NUM, pending ? "font-semibold text-[#b45309]" : "text-muted-foreground")}>
                  {pending ? brl(account.toCheck) : "—"}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
        <TableFooter>
          <TableRow>
            <TableCell className={cn(TD, "font-semibold")}>Consolidado</TableCell>
            <TableCell className={cn(TD, NUM, "font-semibold")}>{brl(data.total.opening)}</TableCell>
            <TableCell className={cn(TD, NUM, "font-semibold")}>{brl(data.total.income)}</TableCell>
            <TableCell className={cn(TD, NUM, "font-semibold")}>{brl(data.total.expense)}</TableCell>
            <TableCell className={cn(TD, NUM, "font-semibold")}>{brl(data.total.closing)}</TableCell>
            <TableCell className={cn(TD, NUM, "font-semibold")}>{brl(data.total.bySystem)}</TableCell>
            <TableCell className={cn(TD, NUM, "font-semibold")}>{brl(data.total.toCheck)}</TableCell>
          </TableRow>
        </TableFooter>
      </Table>
    </div>
  );
}
