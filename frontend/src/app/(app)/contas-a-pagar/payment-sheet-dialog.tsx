"use client";

import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Field, FormError } from "@/components/finance";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { downloadPaymentSheet } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { saveBlob } from "@/lib/documents";
import { brl, formatDate, formatDateTime, type PayableRow } from "@/lib/payables";
import { useFormAction } from "@/lib/use-form-action";

/**
 * Planilha de pagamento da conta Do Connect (fase 3): uma linha por pessoa sem baixa, com a chave Pix completa pedida
 * ao P+ Connect na hora. O arquivo só existe no computador de quem baixou: o Financeiro não guarda a planilha nem a
 * chave. Pede o código do autenticador de novo, e quem não tem autenticador não baixa (revisão de 04/12).
 */
export function PaymentSheetDialog({
  row,
  onClose,
  onDone,
}: {
  row: PayableRow;
  onClose: () => void;
  onDone: () => void;
}) {
  const { user } = useAuth();
  const { error, submitting, run } = useFormAction();
  const [code, setCode] = useState("");
  const hasAuthenticator = Boolean(user?.mfaEnabled);

  function download(event: FormEvent) {
    event.preventDefault();
    run(async () => {
      const { blob, filename } = await downloadPaymentSheet(row.id, code.trim());
      saveBlob(blob, filename);
      toast.success("Planilha de pagamento baixada.");
      onDone();
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="sm:max-w-[560px]">
        <form onSubmit={download} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Baixar planilha de pagamento</DialogTitle>
            <DialogDescription>
              {row.description} · pagamento em {formatDate(row.dueDate)} · {brl(row.pending)} a pagar.
            </DialogDescription>
          </DialogHeader>
          <Alert>
            <AlertDescription>
              A planilha traz a chave Pix completa de cada pessoa, pedida ao P+ Connect agora, e não fica guardada no
              Financeiro: guarde o arquivo só até pagar. O download fica registrado no histórico da conta. Antes de
              pagar, confira a coluna Atenção.
            </AlertDescription>
          </Alert>
          {row.sheetGeneratedAt && (
            <Alert variant="destructive">
              <AlertDescription>
                A planilha desta conta já foi baixada em {formatDateTime(row.sheetGeneratedAt)}. Antes de pagar de
                novo, confira quem já recebeu.
              </AlertDescription>
            </Alert>
          )}
          {hasAuthenticator ? (
            <Field
              label="Código do autenticador *"
              id="ps-code"
              hint="Cada código vale uma vez: para outra planilha, espere o próximo código do aplicativo."
            >
              <Input
                id="ps-code"
                inputMode="numeric"
                autoComplete="one-time-code"
                value={code}
                onChange={(event) => setCode(event.target.value)}
              />
            </Field>
          ) : (
            <Alert variant="destructive">
              <AlertDescription>
                Para baixar a planilha com a chave Pix completa, cadastre o autenticador: ele pede o código de novo a
                cada planilha.
              </AlertDescription>
            </Alert>
          )}
          <FormError message={error} />
          <DialogFooter>
            <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
              Voltar
            </Button>
            <Button type="submit" disabled={submitting || !hasAuthenticator || !code.trim()}>
              {submitting ? "Gerando…" : "Baixar planilha"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
