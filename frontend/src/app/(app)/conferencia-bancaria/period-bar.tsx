"use client";

import { ChevronLeft, ChevronRight, type LucideIcon } from "lucide-react";
import { PeriodPicker } from "@/components/PeriodPicker";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { formatDate, SHIFT_LABELS, type PeriodMode } from "@/lib/payables";

// As mesmas visões de Contas a pagar e a receber (pedido do Bruno, 02/12/2026)
export const PERIOD_MODES: { id: PeriodMode; label: string }[] = [
  { id: "dia", label: "Dia" },
  { id: "semana", label: "Semana" },
  { id: "mes", label: "Mês" },
  { id: "ano", label: "Ano" },
  { id: "tudo", label: "Tudo" },
  { id: "periodo", label: "Período" },
];

function Arrow({ icon: Icon, label, onClick }: { icon: LucideIcon; label: string; onClick: () => void }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="outline" size="icon-sm" aria-label={label} onClick={onClick}>
          <Icon size={16} />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

/**
 * O período da Conferência como em Contas a pagar e a receber: as setas andam um dia, uma semana, um
 * mês ou um ano; a data abre o calendário (dois cliques marcam o início e o fim); o seletor troca a visão.
 */
export function PeriodBar({
  mode,
  start,
  end,
  today,
  calendarOpen,
  onCalendarOpenChange,
  onModeChange,
  onShift,
  onApply,
}: {
  mode: PeriodMode;
  start: string;
  end: string;
  today: string;
  calendarOpen: boolean;
  onCalendarOpenChange: (open: boolean) => void;
  onModeChange: (next: PeriodMode) => void;
  onShift: (step: -1 | 1) => void;
  onApply: (start: string, end: string) => void;
}) {
  const shiftLabels = SHIFT_LABELS[mode];
  return (
    <div className="flex flex-wrap items-center gap-2">
      {shiftLabels && <Arrow icon={ChevronLeft} label={shiftLabels[0]} onClick={() => onShift(-1)} />}
      <PeriodPicker
        label={start && end ? `${formatDate(start)} até ${formatDate(end)}` : "Todo o período"}
        start={start || null}
        end={end || null}
        today={today}
        open={calendarOpen}
        onOpenChange={onCalendarOpenChange}
        onApply={onApply}
      />
      {shiftLabels && <Arrow icon={ChevronRight} label={shiftLabels[1]} onClick={() => onShift(1)} />}
      <Select value={mode} onValueChange={(next) => onModeChange(next as PeriodMode)}>
        <SelectTrigger className="w-[120px] bg-card" aria-label="Visão por período">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {PERIOD_MODES.map((option) => (
            <SelectItem key={option.id} value={option.id}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
