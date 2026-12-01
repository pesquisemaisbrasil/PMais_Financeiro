"use client";

import { TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { ReasonDialog } from "@/components/ReasonDialog";
import { CARD, ErrorBox, NUM, PageHeader, TD, TH } from "@/components/finance";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError } from "@/lib/api";
import { brl, formatDate, formatDateTime } from "@/lib/payables";
import { listDivergences, resolveDivergence, type Divergence } from "@/lib/receipts";
import { cn } from "@/lib/utils";

type View = "abertas" | "resolvidas";

export default function DivergencesPage() {
  const [rows, setRows] = useState<Divergence[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>("abertas");
  const [resolving, setResolving] = useState<Divergence | null>(null);

  const load = useCallback(() => {
    listDivergences().then(
      (list) => {
        setError(null);
        setRows(list);
      },
      (err) => setError(err instanceof ApiError ? err.message : "Não foi possível carregar.")
    );
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function retry() {
    setError(null);
    setRows(null);
    load();
  }

  const open = rows?.filter((row) => !row.resolvedAt) ?? [];
  const resolved = rows?.filter((row) => row.resolvedAt) ?? [];
  const shown = view === "abertas" ? open : resolved;
  const empty = !rows?.length
    ? "Nenhuma divergência. Toda baixa enviada ao Connect foi aceita."
    : view === "abertas"
      ? "Nenhuma divergência aberta."
      : "Nenhuma divergência resolvida ainda.";

  return (
    <main className="p-6">
      <PageHeader
        section="Financeiro"
        title="Divergências"
        icon={TriangleAlert}
        subtitle="Baixas que o P+ Connect recusou. O Pix já saiu do banco, mas o Connect não aceitou marcar as entrevistas como pagas: nada é corrigido sozinho. Confira com o time do Connect e, resolvido, marque aqui o que foi feito."
      />
      {error && <ErrorBox message={error} onRetry={retry} />}
      {!error && rows === null && <Skeleton className="h-32 w-full rounded-2xl" />}
      {rows && (
        <>
          <Tabs value={view} onValueChange={(next) => setView(next as View)} className="mb-4">
            <TabsList>
              <TabsTrigger value="abertas">Abertas {open.length}</TabsTrigger>
              <TabsTrigger value="resolvidas">Resolvidas {resolved.length}</TabsTrigger>
            </TabsList>
          </Tabs>
          {!shown.length ? (
            <div data-tour="lista" className={`${CARD} px-6 py-10 text-center text-sm text-muted-foreground`}>
              {empty}
            </div>
          ) : (
            <div data-tour="lista" className={`${CARD} overflow-x-auto`}>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className={TH}>Projeto</TableHead>
                    <TableHead className={TH}>Pix de</TableHead>
                    <TableHead className={cn(TH, NUM)}>Valor</TableHead>
                    <TableHead className={TH}>Pix em</TableHead>
                    <TableHead className={TH}>O que o Connect disse</TableHead>
                    <TableHead className={TH}>Referência</TableHead>
                    {view === "abertas" ? (
                      <TableHead className={TH}>
                        <span className="sr-only">Ações</span>
                      </TableHead>
                    ) : (
                      <TableHead className={TH}>O que foi feito</TableHead>
                    )}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {shown.map((row) => (
                    <TableRow key={row.paymentRef}>
                      <TableCell className={TD}>{row.projectTitle}</TableCell>
                      <TableCell className={TD}>{row.keyMasked ?? "—"}</TableCell>
                      <TableCell className={cn(TD, NUM, "whitespace-nowrap")}>{row.amount ? brl(row.amount) : "—"}</TableCell>
                      <TableCell className={cn(TD, "whitespace-nowrap")}>{formatDate(row.paidOn)}</TableCell>
                      <TableCell className={cn(TD, "whitespace-normal")}>{row.message}</TableCell>
                      <TableCell className={cn(TD, "font-mono text-xs")}>{row.paymentRef}</TableCell>
                      {view === "abertas" ? (
                        <TableCell className={cn(TD, "text-right")}>
                          <Button
                            variant="outline"
                            size="sm"
                            aria-label={`Marcar como resolvida a ${row.paymentRef}`}
                            onClick={() => setResolving(row)}
                          >
                            Marcar como resolvida
                          </Button>
                        </TableCell>
                      ) : (
                        <TableCell className={cn(TD, "whitespace-normal")}>
                          {row.resolutionNote}
                          <span className="mt-1 block text-xs text-muted-foreground">
                            {row.resolvedBy ?? "—"} em {row.resolvedAt ? formatDateTime(row.resolvedAt) : "—"}
                          </span>
                        </TableCell>
                      )}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </>
      )}

      {resolving && (
        <ReasonDialog
          title="Marcar como resolvida"
          description={`${resolving.projectTitle} · Pix de ${resolving.keyMasked ?? "chave não lida"} · ${
            resolving.amount ? brl(resolving.amount) : "valor não lido"
          } (${resolving.paymentRef}). Só registra o que foi feito: o pagamento não muda, as entrevistas continuam reservadas e nada é reenviado ao Connect. Depois não dá para reabrir.`}
          label="O que foi feito"
          hint="Sem CPF nem chave Pix: eles não são guardados."
          maxLength={500}
          confirm="Marcar como resolvida"
          onClose={() => {
            // outra pessoa pode ter marcado antes: a lista volta atualizada
            setResolving(null);
            load();
          }}
          onConfirm={async (note) => {
            await resolveDivergence(resolving.paymentRef, note);
            setResolving(null);
            toast.success("Divergência marcada como resolvida.");
            load();
          }}
        />
      )}
    </main>
  );
}
