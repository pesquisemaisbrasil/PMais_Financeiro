"use client";

import { useState } from "react";
import { Field, FormError } from "@/components/finance";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useFormAction } from "@/lib/use-form-action";

/** Pede o motivo antes de uma ação que fica no histórico (estorno, cancelamento, tirar documento). */
export function ReasonDialog({
  title,
  description,
  confirm,
  destructive,
  label = "Motivo",
  hint,
  maxLength,
  onClose,
  onConfirm,
}: {
  title: string;
  description: string;
  confirm: string;
  destructive?: boolean;
  /** O que a pessoa escreve ("Motivo" ou, na divergência, "O que foi feito"). */
  label?: string;
  /** Dica embaixo do campo (ex.: o que não se escreve nele). */
  hint?: string;
  /** O limite do servidor, para a pessoa não descobrir só no erro. */
  maxLength?: number;
  onClose: () => void;
  onConfirm: (reason: string) => Promise<void>;
}) {
  const { error, submitting, run } = useFormAction();
  const [reason, setReason] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <Field label={`${label} *`} id="rs-motivo" hint={hint}>
          <Input
            id="rs-motivo"
            autoFocus
            maxLength={maxLength}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </Field>
        <FormError message={localError ?? error} />
        <DialogFooter>
          <Button variant="outline" disabled={submitting} onClick={onClose}>
            Voltar
          </Button>
          <Button
            variant={destructive ? "destructive" : "default"}
            disabled={submitting}
            onClick={() => {
              if (!reason.trim()) return setLocalError(`Diga ${label === "Motivo" ? "o motivo" : label.toLowerCase()}.`);
              setLocalError(null);
              void run(() => onConfirm(reason.trim()));
            }}
          >
            {confirm}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
