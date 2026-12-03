"use client";

import { MONEY_COL, NUM, TD, Tag } from "@/components/finance";
import { SortHead, useSort } from "@/components/RecordParts";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { brl } from "@/lib/payables";
import { balanceName, type PersonBalance } from "@/lib/receipts";
import { arrange, type SortValue } from "@/lib/sort";
import { cn } from "@/lib/utils";

type Column = "name" | "earned" | "paid" | "advanced" | "advanceToPay" | "totalToPay";

function sortValue(row: PersonBalance, column: Column): SortValue {
  if (column === "name") return balanceName(row);
  return Number(row[column]);
}

/**
 * O saldo de cada pessoa do envio no Connect (fase 1 da integração, Q63): o que ela fez, o que já
 * recebeu, o adiantamento e o que ainda falta pagar. Só para conferir: a baixa segue os comprovantes.
 */
export function BalancesPanel({ balances }: { balances: PersonBalance[] | null }) {
  const [sort, changeSort] = useSort<Column>();
  if (balances === null) {
    return (
      <p className="text-xs text-muted-foreground">
        O saldo de cada pessoa no Connect não está disponível agora. A conferência dos comprovantes continua normal.
      </p>
    );
  }
  if (balances.length === 0) return null;
  return (
    <section aria-labelledby="saldo-connect" className="rounded-xl border border-border">
      <div className="px-4 pt-3">
        <h3 id="saldo-connect" className="text-sm font-semibold text-brand-cinza-escuro">
          Saldo no Connect
        </h3>
        <p className="text-xs text-muted-foreground">
          O que cada pessoa deste envio fez no projeto, o que já recebeu e o que ainda falta pagar, com o adiantamento.
        </p>
      </div>
      {/* lista longa: rola dentro do quadro, para "Confirmar baixa" continuar perto */}
      <div className="max-h-[28rem] overflow-auto [&_[data-slot=table-container]]:overflow-visible">
        <Table>
          <TableHeader className="sticky top-0 z-10 bg-card">
            <TableRow>
              <SortHead label="Pessoa" column="name" sort={sort} onSort={changeSort} className="w-full" />
              <SortHead label="Feito" column="earned" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
              <SortHead label="Já pago" column="paid" sort={sort} onSort={changeSort} numeric className={MONEY_COL} />
              <SortHead
                label="Adiantado"
                column="advanced"
                sort={sort}
                onSort={changeSort}
                numeric
                className={MONEY_COL}
              />
              <SortHead
                label="Adiant. a pagar"
                title="Adiantamento a pagar"
                column="advanceToPay"
                sort={sort}
                onSort={changeSort}
                numeric
                className={MONEY_COL}
              />
              <SortHead
                label="Total a pagar"
                column="totalToPay"
                sort={sort}
                onSort={changeSort}
                numeric
                className={MONEY_COL}
              />
            </TableRow>
          </TableHeader>
          <TableBody>
            {arrange(balances, sort, sortValue).map((row) => (
              <TableRow key={row.interviewerId}>
                <TableCell className={cn(TD, "whitespace-normal font-medium text-brand-cinza-escuro")}>
                  {balanceName(row)}
                  {Number(row.negativeValue) > 0 && (
                    <div className="mt-1">
                      <Tag color="ambar">Saldo negativo de {brl(row.negativeValue)}</Tag>
                    </div>
                  )}
                </TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(row.earned)}</TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(row.paid)}</TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(row.advanced)}</TableCell>
                <TableCell className={cn(TD, NUM)}>{brl(row.advanceToPay)}</TableCell>
                <TableCell className={cn(TD, NUM, "font-medium")}>{brl(row.totalToPay)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}
