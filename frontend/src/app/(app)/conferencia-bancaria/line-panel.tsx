"use client";

import { Undo2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { DateInput } from "@/components/DateInput";
import { CARD, Field, FormError, Tag } from "@/components/finance";
import { SearchSelect } from "@/components/SearchSelect";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api";
import {
  CLASSIFICATIONS,
  checkReconcile,
  lineBadge,
  listSuggestions,
  markException,
  needsInvoice,
  reasonsText,
  reconcileLine,
  type Suggestion,
  type Transaction,
} from "@/lib/bank";
import { brl, formatDate, formatDateTime } from "@/lib/payables";
import { useFormAction } from "@/lib/use-form-action";
import { cn } from "@/lib/utils";

/**
 * A linha do extrato escolhida, ao lado da lista (como no protótipo): conciliada, o que foi feito e
 * Desfazer; pendente, os lançamentos que podem ser a origem dela (valor igual e até 3 dias) ou a
 * exceção com motivo. Quem usa passa `key={line.id}`: trocar de linha começa do zero.
 */
export function LinePanel({
  line,
  onClose,
  onDone,
  onUndo,
}: {
  line: Transaction;
  onClose: () => void;
  onDone: (message: string) => void;
  onUndo: () => void;
}) {
  const done = line.reconciliation;
  const outgoing = Number(line.amount) < 0;
  const badge = lineBadge(line);

  return (
    <aside aria-label="Linha escolhida" className={cn(CARD, "flex flex-col gap-3 p-4")}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xs font-semibold text-muted-foreground">Linha do extrato</p>
          <p className={cn("text-xl font-semibold tabular-nums", outgoing ? "text-[#b91c1c]" : "text-[#047857]")}>
            {brl(line.amount)}
          </p>
        </div>
        <Button variant="ghost" size="icon-sm" aria-label="Fechar a linha" onClick={onClose}>
          <X size={16} aria-hidden />
        </Button>
      </div>
      <div>
        <p className="text-sm font-medium text-brand-cinza-escuro">{line.description}</p>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          {formatDate(line.postedOn)} · {outgoing ? "Saída" : "Entrada"} <Tag color={badge.color}>{badge.label}</Tag>
        </p>
      </div>

      {done ? (
        <div className="flex flex-col gap-1 border-t border-border pt-3">
          <p className="text-xs font-semibold text-muted-foreground">
            {done.kind === "excecao" ? "Exceção" : "Conciliada com"}
          </p>
          <p className="text-sm font-medium text-brand-cinza-escuro">{done.label}</p>
          <p className="text-xs text-muted-foreground">
            {done.classificationLabel ?? "Sem classificação"}
            {done.nfNumber ? ` · NF ${done.nfNumber}` : ""}
            {done.nfIssuedOn ? ` de ${formatDate(done.nfIssuedOn)}` : ""}
          </p>
          <p className="text-xs text-muted-foreground">
            {done.by ?? "—"} em {formatDateTime(done.at)}
          </p>
          <Button variant="outline" size="sm" className="mt-2 w-fit" onClick={onUndo}>
            <Undo2 size={14} aria-hidden />
            Desfazer
          </Button>
        </div>
      ) : (
        <Pending line={line} onDone={onDone} />
      )}
    </aside>
  );
}

/** As sugestões, a classificação e a exceção de uma linha pendente. */
function Pending({ line, onDone }: { line: Transaction; onDone: (message: string) => void }) {
  const { error, submitting, run } = useFormAction();
  const [found, setFound] = useState<Suggestion[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Suggestion | null>(null);
  const [excepting, setExcepting] = useState(false);
  const [classification, setClassification] = useState("");
  const [nfNumber, setNfNumber] = useState("");
  const [nfIssuedOn, setNfIssuedOn] = useState("");
  const [reason, setReason] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  // gravou: os botões ficam parados até a lista recarregar e o painel ser montado de novo (revisão de 01/12)
  const [done, setDone] = useState(false);
  const outgoing = Number(line.amount) < 0;

  useEffect(() => {
    let live = true;
    listSuggestions(line.id).then(
      (list) => live && setFound(list),
      (err) => {
        if (!live) return;
        setFound([]);
        setLoadError(err instanceof ApiError ? err.message : "Não foi possível buscar os lançamentos agora.");
      }
    );
    return () => {
      live = false;
    };
  }, [line.id]);

  function choose(suggestion: Suggestion) {
    setChosen(suggestion);
    setExcepting(false);
    setLocalError(null);
    // o lançamento já diz como classificar e qual é a nota; a pessoa confere e muda se precisar
    setClassification(suggestion.classification ?? "");
    setNfNumber(suggestion.nfNumber ?? "");
    setNfIssuedOn(suggestion.nfIssuedOn ?? "");
  }

  function startException() {
    setChosen(null);
    setClassification("");
    setLocalError(null);
    setExcepting((open) => !open);
  }

  async function reconcile() {
    if (!chosen) return;
    const refusal = checkReconcile({ classification, nfNumber, nfIssuedOn });
    if (refusal) return setLocalError(refusal);
    setLocalError(null);
    await run(async () => {
      await reconcileLine(line.id, {
        targetKind: chosen.targetKind,
        targetId: chosen.targetId,
        itemId: chosen.itemId,
        classification,
        nfNumber: needsInvoice(classification) ? nfNumber.trim() : null,
        nfIssuedOn: needsInvoice(classification) ? nfIssuedOn : null,
      });
      setDone(true);
      onDone("Linha conciliada.");
    });
  }

  async function except() {
    if (!reason.trim()) return setLocalError("Diga o motivo da exceção.");
    if (!classification) return setLocalError("Escolha a classificação da linha.");
    setLocalError(null);
    await run(async () => {
      await markException(line.id, { reason: reason.trim(), classification });
      setDone(true);
      onDone("Linha marcada como exceção.");
    });
  }

  return (
    <>
      <div className="flex flex-col gap-2 border-t border-border pt-3">
        <p className="text-xs font-semibold text-muted-foreground">Sugestões</p>
        {found === null ? (
          <p role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
            <Spinner aria-label="Buscando" className="size-4" />
            Buscando lançamentos…
          </p>
        ) : found.length ? (
          <ul className="flex flex-col gap-2" aria-label="Lançamentos sugeridos">
            {found.map((suggestion) => {
              const selected = chosen?.targetId === suggestion.targetId && chosen?.itemId === suggestion.itemId;
              return (
                <li key={`${suggestion.targetKind}-${suggestion.targetId}-${suggestion.itemId ?? 0}`}>
                  <Button
                    type="button"
                    variant="outline"
                    aria-pressed={selected}
                    className={cn(
                      "h-auto w-full justify-start whitespace-normal px-3 py-2.5 text-left",
                      selected && "border-brand-azul-deep bg-brand-azul-deep/10"
                    )}
                    onClick={() => choose(suggestion)}
                  >
                    <span className="flex min-w-0 flex-col gap-0.5">
                      <span className="text-[13px] font-semibold text-brand-cinza-escuro">
                        {suggestion.description}
                        {suggestion.who ? ` · ${suggestion.who}` : ""}
                      </span>
                      <span className="text-xs font-normal text-muted-foreground">
                        {suggestion.projectCodes.length
                          ? `${suggestion.projectCodes.map((code) => `PRJ-${code}`).join(", ")} · `
                          : ""}
                        {suggestion.targetKind === "payable" ? "pago" : "recebido"} em {formatDate(suggestion.paidOn)} ·{" "}
                        {brl(suggestion.amount)}
                      </span>
                      <span className="text-xs font-normal text-brand-azul-deep">{reasonsText(suggestion)}</span>
                    </span>
                  </Button>
                </li>
              );
            })}
          </ul>
        ) : (
          <Alert>
            <AlertDescription>
              {loadError ??
                `Nenhum lançamento com baixa de ${brl(Math.abs(Number(line.amount)))} até 3 dias dessa linha. Dê a baixa no Contas a ${outgoing ? "pagar" : "receber"} ou marque a linha como exceção.`}
            </AlertDescription>
          </Alert>
        )}

        {chosen && (
          <div className="flex flex-col gap-3 rounded-xl border border-border p-3">
            <Field label="Classificação *" id="cl-class" hint="O que a contabilidade vai ler nesta linha.">
              <SearchSelect id="cl-class" value={classification} onChange={setClassification} options={CLASSIFICATIONS} />
            </Field>
            {needsInvoice(classification) && (
              <div className="grid gap-3">
                <Field label="Número da nota *" id="cl-nf">
                  <Input id="cl-nf" value={nfNumber} onChange={(event) => setNfNumber(event.target.value)} />
                </Field>
                <Field label="Emissão da nota *" id="cl-nf-data">
                  <DateInput id="cl-nf-data" value={nfIssuedOn} onChange={(event) => setNfIssuedOn(event.target.value)} />
                </Field>
              </div>
            )}
            <Button type="button" disabled={submitting || done} onClick={() => void reconcile()}>
              Conciliar
            </Button>
          </div>
        )}
      </div>

      <div className="flex flex-col gap-3 border-t border-border pt-3">
        <Button type="button" variant="outline" size="sm" className="w-fit" aria-expanded={excepting} onClick={startException}>
          Marcar exceção
        </Button>
        {excepting && (
          <div className="flex flex-col gap-3 rounded-xl border border-border p-3">
            <p className="text-xs text-muted-foreground">
              Exceção é a linha que não tem lançamento (tarifa, rendimento, transferência entre contas). Ela conta como
              conciliada, e o motivo fica no histórico.
            </p>
            <Field label="Motivo *" id="ex-motivo">
              <Input id="ex-motivo" value={reason} onChange={(event) => setReason(event.target.value)} />
            </Field>
            <Field label="Classificação *" id="ex-class" hint="O que a contabilidade vai ler nesta linha.">
              <SearchSelect id="ex-class" value={classification} onChange={setClassification} options={CLASSIFICATIONS} />
            </Field>
            <Button type="button" disabled={submitting || done} onClick={() => void except()}>
              Confirmar exceção
            </Button>
          </div>
        )}
        <FormError message={localError ?? error} />
      </div>
    </>
  );
}
