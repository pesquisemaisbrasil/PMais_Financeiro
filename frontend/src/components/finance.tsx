"use client";

import {
  Ban,
  Replace,
  CalendarClock,
  CircleCheck,
  CircleDot,
  CircleHelp,
  Clock,
  Link2,
  PiggyBank,
  TriangleAlert,
  Undo2,
  type LucideIcon,
} from "lucide-react";
import { Fragment } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Situation } from "@/lib/payables";
import { cn } from "@/lib/utils";

const COLORS = {
  verde: "bg-brand-verde/15 text-[#047857]",
  ambar: "bg-[#fef3c7] text-[#b45309]",
  vermelho: "bg-[#fee2e2] text-[#b91c1c]",
  azul: "bg-brand-azul-deep/15 text-brand-azul-deep",
  cinza: "bg-brand-cinza-claro text-brand-cinza-escuro",
  roxo: "bg-brand-roxo/10 text-brand-roxo",
};

export function Tag({
  color,
  icon: Icon,
  children,
}: {
  color: keyof typeof COLORS;
  icon?: LucideIcon;
  children: React.ReactNode;
}) {
  return (
    <Badge variant="secondary" className={cn("gap-1 rounded-full border-0 px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15", COLORS[color])}>
      {Icon && <Icon size={13} />}
      {children}
    </Badge>
  );
}

const SITUATIONS: Record<Situation, [string, keyof typeof COLORS, LucideIcon]> = {
  pago: ["Paga", "verde", CircleCheck],
  parcial: ["Parcial", "azul", CircleDot],
  vencido: ["Vencida", "vermelho", TriangleAlert],
  hoje: ["Vence hoje", "ambar", CalendarClock],
  a_vencer: ["A vencer", "cinza", Clock],
  devolvido: ["Devolvida", "vermelho", Undo2],
  cancelado: ["Cancelada", "cinza", Ban],
  substituido: ["Substituída", "cinza", Replace],
};

/** O nome da situação, como no selo (para ordenar pela situação que a pessoa vê). */
export function situationLabel(situation: Situation): string {
  return SITUATIONS[situation][0];
}

export function SituationTag({ situation }: { situation: Situation }) {
  const [label, color, icon] = SITUATIONS[situation];
  return (
    <Tag color={color} icon={icon}>
      {label}
    </Tag>
  );
}

export function OriginTag({ origin }: { origin: string }) {
  if (origin === "connect") {
    return (
      <Tag color="azul" icon={Link2}>
        Do Connect
      </Tag>
    );
  }
  if (origin === "incentivo") return <Tag color="roxo">Incentivos</Tag>;
  if (origin === "folha") return <Tag color="cinza">Folha</Tag>;
  if (origin === "relatorio") return <Tag color="azul">Importado de relatório</Tag>;
  return null;
}

export function ProvisionTag() {
  return (
    <Tag color="roxo" icon={PiggyBank}>
      Provisão
    </Tag>
  );
}

export function PageHeader({
  overline,
  section,
  title,
  icon: Icon,
  subtitle,
  actions,
}: {
  overline?: string;
  /** A seção do menu da tela ("Financeiro"): o título fica "Financeiro - Contas a pagar". */
  section?: string;
  title: string;
  icon: LucideIcon;
  subtitle?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div data-tour="tela" className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div>
        {overline && (
          <div className="mb-1 text-xs font-semibold uppercase tracking-[.05em] text-brand-azul-deep">{overline}</div>
        )}
        <div className="flex items-center gap-1.5">
          <h1 className="flex items-center gap-2.5 text-xl font-semibold text-brand-cinza-escuro">
            <span className="grid size-8 place-items-center rounded-lg bg-brand-azul-deep/10 text-brand-azul-deep">
              <Icon size={18} />
            </span>
            {section ? `${section} - ${title}` : title}
          </h1>
          {/* a explicação da tela fica no "?" ao lado do título, não num texto embaixo (pedido do Bruno, 10/12) */}
          {subtitle && (
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Sobre esta tela"
                  className="size-7 rounded-full text-brand-cinza-escuro/50 hover:text-brand-azul-deep"
                >
                  <CircleHelp size={17} />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="bottom" align="start" className="max-w-[380px] text-[13px] leading-relaxed">
                {subtitle}
              </TooltipContent>
            </Tooltip>
          )}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
      <span>{message}</span>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Tentar de novo
        </Button>
      )}
    </div>
  );
}

// Classes que se repetem nas tabelas: mesmo visual do protótipo validado com o financeiro.
export const CARD = "rounded-xl border border-border bg-card shadow-sm";
export const TH = "px-4 py-3 text-xs font-medium text-muted-foreground";
export const TD = "px-4 py-3.5 text-[13px]";
export const NUM = "text-right tabular-nums";
/** Coluna de valor numa tabela de totais: todas com a mesma largura, juntas à direita (02/12, Bruno: tudo no padrão). */
// 140 px cabe "R$ 9.999.999,99" e deixa o Saldo do mês inteiro num notebook de 1366 px (revisão de 03/12)
export const MONEY_COL = "w-[140px] min-w-[140px]";

/** O texto com cada "*" (campo obrigatório) em vermelho. */
export function RedStars({ text }: { text: string }) {
  return text.split("*").map((part, index) =>
    index === 0 ? (
      part
    ) : (
      <Fragment key={index}>
        <span className="text-red-600">*</span>
        {part}
      </Fragment>
    ),
  );
}

/** Recuo do que fica embaixo de um campo `inline`: a largura do nome (150px) mais o espaço (12px). */
export const INLINE_OFFSET = "sm:pl-[162px]";

export function Field({
  label,
  id,
  hint,
  inline = false,
  children,
}: {
  label: string;
  id: string;
  hint?: string;
  /** O nome à esquerda do campo, como nas telas do sistema antigo (a partir da tela pequena). */
  inline?: boolean;
  children: React.ReactNode;
}) {
  if (inline) {
    return (
      <div className="grid gap-1.5 sm:grid-cols-[150px_minmax(0,1fr)] sm:items-start sm:gap-x-3">
        <Label htmlFor={id} className="text-[13px] font-semibold sm:min-h-9 sm:justify-end sm:text-right">
          <RedStars text={label} />
        </Label>
        {children}
        {hint && <span className="text-xs text-muted-foreground sm:col-start-2">{hint}</span>}
      </div>
    );
  }
  return (
    <div className="flex min-w-0 max-w-full flex-col gap-1.5">
      <Label htmlFor={id} className="text-[13px] font-semibold">
        <RedStars text={label} />
      </Label>
      {children}
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </div>
  );
}

export function FormError({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <Alert variant="destructive" className="mb-2">
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  );
}

// As abas da conta e do título têm cara de botão: separadas, com contorno, e a escolhida fica na cor da
// marca. As classes ficam inteiras: o Tailwind não enxerga nome montado.
export const TAB_BUTTON =
  "h-9 flex-none gap-1.5 rounded-lg border border-border bg-card px-3.5 text-[13px] font-medium text-foreground/70 shadow-none hover:border-brand-azul-deep/40 hover:bg-accent hover:text-brand-azul-deep data-[state=active]:border-transparent data-[state=active]:bg-brand-azul-deep data-[state=active]:text-white";
export const TAB_BUTTON_DANGER =
  "border-red-200 text-[#b91c1c] hover:border-red-300 hover:bg-red-50 hover:text-[#b91c1c] data-[state=active]:bg-[#b91c1c] data-[state=active]:text-white";
