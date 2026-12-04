"use client";

import { useState } from "react";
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
import { brl, formatDate, type PayableRow } from "@/lib/payables";
import { useFormAction } from "@/lib/use-form-action";

/**
 * Planilha de pagamento da conta Do Connect (fase 3): uma linha por pessoa sem baixa, com a chave Pix completa pedida
 * ao P+ Connect na hora. O arquivo só existe no computador de quem baixou: o Financeiro não guarda a planilha nem a
 * chave. Quem tem autenticador digita o código, como no Confirmar baixa.
 */
export function PaymentSheetDialog({ row, onClose }: { row: PayableRow; onClose: () => void }) {
  const { user } = useAuth();
  const { error, submitting, run } = useFormAction();
  const [code, setCode] = useState("");
  const needsCode = Boolean(user?.mfaEnabled);

  function download() {
    run(async () => {
      const { blob, filename } = await downloadPaymentSheet(row.id, needsCode ? code.trim() : null);
      saveBlob(blob, filename);
      toast.success("Planilha de pagamento baixada.");
      onClose();
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="sm:max-w-[520px]">
        <DialogHeader>
          <DialogTitle>Baixar planilha de pagamento</DialogTitle>
          <DialogDescription>
            {row.description} · pagamento em {formatDate(row.dueDate)} · {brl(row.pending)} a pagar.
          </DialogDescription>
        </DialogHeader>
        <Alert>
          <AlertDescription>
            A planilha traz a chave Pix completa de cada pessoa, pedida ao P+ Connect agora, e não fica guardada no
            Financeiro: guarde o arquivo só até pagar. Antes de pagar, confira a coluna Atenção.
          </AlertDescription>
        </Alert>
        {needsCode && (
          <Field label="Código do autenticador *" id="ps-code" hint="Para ver a chave Pix completa.">
            <Input
              id="ps-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
          </Field>
        )}
        <FormError message={error} />
        <DialogFooter>
          <Button variant="outline" disabled={submitting} onClick={onClose}>
            Voltar
          </Button>
          <Button disabled={submitting || (needsCode && !code.trim())} onClick={download}>
            Baixar planilha
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
