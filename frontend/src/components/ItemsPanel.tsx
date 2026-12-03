"use client";

import { Download, Info, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { NUM, TD, TH, Tag } from "@/components/finance";
import { SortHead, useSort } from "@/components/RecordParts";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  brl,
  formatDate,
  inssAmount,
  itemIsPaid,
  itemPaymentLabel,
  noteLabel,
  originNotes,
  plural,
  toCents,
  type PayableDetail,
  type PayableItem,
} from "@/lib/payables";
import { arrange, type SortValue } from "@/lib/sort";
import { cn } from "@/lib/utils";
import { matchesSearch } from "@/lib/search";
import { ApiError, downloadDocument } from "@/lib/api";
import { saveBlob } from "@/lib/documents";
import type { Attachment } from "@/lib/payables";

type Filter = "todos" | "abertos" | "pagos";
type Column = "name" | "pix" | "survey" | "note" | "amount" | "situation";

function sortValue(payable: PayableDetail) {
  return (item: PayableItem, column: Column): SortValue => {
    if (column === "name") return item.name;
    if (column === "pix") return item.pixMasked;
    if (column === "survey") return item.surveyDate;
    if (column === "note") return noteLabel(item);
    if (column === "amount") return Number(item.amount);
    return itemPaymentLabel(payable, item);
  };
}

/**
 * Pessoas do lançamento agrupado, abertas na própria linha da lista (kickoff de 03/11, K3): o resumo
 * de quantas já foram pagas, de onde o lançamento veio, a busca por nome, as abas Todos, Em aberto e
 * Pagos e o detalhe de cada uma (chave Pix mascarada, nota, valor e situação).
 */
export function ItemsPanel({ payable }: { payable: PayableDetail }) {
  const [term, setTerm] = useState("");
  const [filter, setFilter] = useState<Filter>("todos");
  const [sort, changeSort] = useSort<Column>();
  const paid = useMemo(() => new Set(payable.items.filter((item) => itemIsPaid(payable, item)).map((item) => item.id)), [payable]);
  const openTotal = useMemo(
    () => payable.items.filter((item) => !paid.has(item.id)).reduce((sum, item) => sum + toCents(item.amount), 0) / 100,
    [payable.items, paid]
  );
  const items = useMemo(() => {
    return payable.items.filter(
      (item) =>
        (filter === "todos" || (filter === "pagos") === paid.has(item.id)) &&
        // a regra de toda busca do sistema: sem acento, sem diferença de maiúscula, palavras em qualquer ordem
        matchesSearch(item.name, term)
    );
  }, [payable.items, paid, term, filter]);
  // Só incentivo tem data da pesquisa e chave Pix: nas outras folhas a coluna ficaria vazia.
  const withSurvey = payable.items.some((item) => item.surveyDate);
  const withPix = payable.origin === "incentivo" || payable.items.some((item) => item.pixMasked);
  const total = payable.items.length;
  const counts: Record<Filter, number> = { todos: total, abertos: total - paid.size, pagos: paid.size };
  // O comprovante Pix de cada pessoa, da baixa pelos comprovantes (27/11/2026)
  const receipts = new Map(
    (payable.attachments ?? []).filter((a) => a.itemId).map((a) => [a.itemId as number, a] as const)
  );
  async function download(attachment: Attachment) {
    try {
      saveBlob(await downloadDocument(payable.id, attachment.id), attachment.name);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Não foi possível baixar o comprovante");
    }
  }
  const notes = originNotes(payable.origin);
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <strong className="text-[13px]">
            {plural(total, "pessoa", "pessoas")} · {brl(payable.amount)}
          </strong>
          <span className="text-xs text-muted-foreground">
            {paid.size} de {total} pagos · {brl(openTotal)} em aberto
          </span>
        </div>
        <div className="relative w-full max-w-[260px]">
          <Search size={16} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-brand-cinza-escuro/40" />
          <Input
            className="h-8 bg-card pl-8 text-[13px]"
            aria-label="Buscar pessoa"
            placeholder="Buscar pessoa neste lançamento…"
            value={term}
            onChange={(event) => setTerm(event.target.value)}
          />
        </div>
      </div>
      {notes.length > 0 && (
        <ul className="mb-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
          {notes.map((note) => (
            <li key={note} className="flex items-center gap-1.5">
              <Info size={13} aria-hidden className="shrink-0" />
              {note}
            </li>
          ))}
        </ul>
      )}
      <Tabs value={filter} onValueChange={(next) => setFilter(next as Filter)} className="mb-3">
        <TabsList>
          {(
            [
              ["todos", "Todos"],
              ["abertos", "Em aberto"],
              ["pagos", "Pagos"],
            ] as const
          ).map(([id, label]) => (
            <TabsTrigger key={id} value={id}>
              {label} <span className="ml-1 tabular-nums text-muted-foreground">{counts[id]}</span>
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
      {items.length ? (
        <div className="max-h-[360px] overflow-y-auto rounded-xl border border-border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <SortHead label="Pessoa" column="name" sort={sort} onSort={changeSort} />
                {withPix && <SortHead label="Chave Pix" column="pix" sort={sort} onSort={changeSort} />}
                {withSurvey && <SortHead label="Data da pesquisa" column="survey" sort={sort} onSort={changeSort} />}
                <SortHead label="Nota" column="note" sort={sort} onSort={changeSort} />
                <SortHead label="Valor" column="amount" sort={sort} onSort={changeSort} numeric />
                <SortHead label="Situação" column="situation" sort={sort} onSort={changeSort} />
                {receipts.size > 0 && <TableHead className={TH}>Comprovante</TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {arrange(items, sort, sortValue(payable)).map((item) => (
                <TableRow key={item.id}>
                  <TableCell className={cn(TD, "font-medium text-brand-cinza-escuro")}>{item.name}</TableCell>
                  {withPix && (
                    <TableCell className={cn(TD, "tabular-nums text-muted-foreground")}>{item.pixMasked ?? "—"}</TableCell>
                  )}
                  {withSurvey && <TableCell className={TD}>{formatDate(item.surveyDate)}</TableCell>}
                  <TableCell className={TD}>
                    <span className="flex flex-wrap items-center gap-1.5">
                      {noteLabel(item)}
                      {item.invoiceStatus === "Pendente" && <Tag color="ambar">NF pendente</Tag>}
                      {item.invoiceStatus === "Recebida" && <Tag color="verde">NF recebida</Tag>}
                    </span>
                    {item.invoiceDate && (
                      <span className="block text-xs text-muted-foreground">emitida em {formatDate(item.invoiceDate)}</span>
                    )}
                  </TableCell>
                  <TableCell className={cn(TD, NUM, "font-bold")}>
                    {brl(item.amount)}
                    {item.grossAmount && (
                      <span className="block text-xs font-normal text-muted-foreground">
                        bruto {brl(item.grossAmount)} · INSS −{brl(inssAmount(item.grossAmount, item.amount))}
                      </span>
                    )}
                  </TableCell>
                  <TableCell className={cn(TD, "text-muted-foreground")}>{itemPaymentLabel(payable, item)}</TableCell>
                  {receipts.size > 0 && (
                    <TableCell className={TD}>
                      {paid.has(item.id) && receipts.get(item.id) ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={`Baixar o comprovante de ${item.name}`}
                          onClick={() => download(receipts.get(item.id) as Attachment)}
                        >
                          <Download size={14} />
                          PDF
                        </Button>
                      ) : (
                        "—"
                      )}
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : (
        <p className="py-3 text-center text-sm text-muted-foreground">
          {term.trim() ? "Ninguém com esse nome." : "Ninguém nessa situação."}
        </p>
      )}
    </div>
  );
}
