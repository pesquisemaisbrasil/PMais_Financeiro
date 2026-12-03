"use client";

import { useState } from "react";
import { SortHead } from "@/components/RecordParts";
import { FormError, NUM, TD } from "@/components/finance";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { classificationLabel, reasonsText, type StrongSuggestion } from "@/lib/bank";
import { brl, formatDate, plural } from "@/lib/payables";
import { arrange, nextSort, type SortState } from "@/lib/sort";
import { useFormAction } from "@/lib/use-form-action";
import { cn } from "@/lib/utils";

type Column = "postedOn" | "description" | "amount" | "launch" | "classification";

function sortValue(item: StrongSuggestion, column: Column): string | number | null {
  if (column === "amount") return Number(item.amount);
  if (column === "launch") return item.suggestion.description;
  if (column === "classification") return classificationLabel(item.suggestion.classification);
  return item[column];
}

/** Antes de conciliar em lote, a pessoa confere cada linha e o lançamento que ela vai ganhar. */
export function AcceptDialog({
  items,
  onClose,
  onConfirm,
}: {
  items: StrongSuggestion[];
  onClose: () => void;
  onConfirm: () => Promise<void>;
}) {
  const { error, submitting, run } = useFormAction();
  const [sort, setSort] = useState<SortState<Column>>(null);
  const changeSort = (column: Column) => setSort((current) => nextSort(current, column));
  const count = plural(items.length, "linha", "linhas");
  // o total dá contexto ao número de linhas (revisão de 01/12)
  const total = items.reduce((sum, item) => sum + Math.round(Math.abs(Number(item.amount)) * 100), 0) / 100;

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[900px]">
        <DialogHeader>
          <DialogTitle>Conciliar as sugestões</DialogTitle>
          <DialogDescription>
            Só entram as sugestões seguras: um lançamento claramente à frente dos outros, no mesmo dia ou com o nome na
            descrição, com a classificação preenchida. Confira antes. Dá para desfazer uma a uma, com o motivo.
            <span className="mt-1 block font-medium text-foreground">
              {count} · {brl(total)}
            </span>
          </DialogDescription>
        </DialogHeader>
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <SortHead label="Data" column="postedOn" sort={sort} onSort={changeSort} />
                <SortHead label="No extrato" column="description" sort={sort} onSort={changeSort} />
                <SortHead label="Valor" column="amount" sort={sort} onSort={changeSort} numeric />
                <SortHead label="Lançamento" column="launch" sort={sort} onSort={changeSort} />
                <SortHead label="Classificação" column="classification" sort={sort} onSort={changeSort} />
              </TableRow>
            </TableHeader>
            <TableBody>
              {arrange(items, sort, sortValue).map(({ transactionId, postedOn, description, amount, suggestion }) => (
                <TableRow key={transactionId}>
                  <TableCell className={cn(TD, "whitespace-nowrap")}>{formatDate(postedOn)}</TableCell>
                  <TableCell className={cn(TD, "whitespace-normal")}>{description}</TableCell>
                  <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{brl(amount)}</TableCell>
                  <TableCell className={cn(TD, "whitespace-normal")}>
                    {suggestion.description}
                    {suggestion.who ? ` · ${suggestion.who}` : ""}
                    <span className="block text-xs text-muted-foreground">{reasonsText(suggestion)}</span>
                  </TableCell>
                  <TableCell className={TD}>
                    {classificationLabel(suggestion.classification)}
                    {suggestion.classification === "nf" && suggestion.nfNumber
                      ? ` · NF ${suggestion.nfNumber}${suggestion.nfIssuedOn ? ` de ${formatDate(suggestion.nfIssuedOn)}` : ""}`
                      : ""}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
        <FormError message={error} />
        <DialogFooter>
          <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
            Voltar
          </Button>
          <Button type="button" disabled={submitting} onClick={() => void run(onConfirm)}>
            Conciliar {count} · {brl(total)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
