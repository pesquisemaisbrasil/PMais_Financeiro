"use client";

import {
  CalendarClock,
  CalendarDays,
  ClipboardCheck,
  FileCheck,
  HandCoins,
  House,
  Landmark,
  Link2,
  PiggyBank,
  TriangleAlert,
  Undo2,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CARD, ErrorBox, NUM, PageHeader, ProvisionTag, SituationTag, TD, Tag, situationLabel } from "@/components/finance";
import { CardTitle, ICON_COLORS, Kpi } from "@/components/Kpi";
import { SortHead, useSort } from "@/components/RecordParts";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { screenAllowed } from "@/lib/access";
import { ApiError, getHome } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { brl, formatDate, greeting, plural, weekday, type AttentionItem, type HomeSummary } from "@/lib/payables";
import { arrange, type SortValue } from "@/lib/sort";
import { cn } from "@/lib/utils";

const ATTENTION_ICONS: Record<AttentionItem["kind"], [LucideIcon, keyof typeof ICON_COLORS]> = {
  vencidas: [TriangleAlert, "vermelho"],
  hoje: [CalendarClock, "ambar"],
  devolvida: [Undo2, "vermelho"],
  connect: [Link2, "azul"],
  "conferencia-connect": [ClipboardCheck, "azul"],
  provisoes: [PiggyBank, "ambar"],
};

type Week = HomeSummary["cashflow"][number] & { order: number };
type WeekColumn = "week" | "inflow" | "outflow" | "balance";
type Upcoming = HomeSummary["upcoming"][number];
type UpcomingColumn = "dueDate" | "type" | "payee" | "description" | "situation" | "pending";

/** A semana ordena pela data (o nome "dd/mm a dd/mm" não vira o ano na ordem certa). */
function weekValue(week: Week, column: WeekColumn): SortValue {
  if (column === "week") return week.order;
  const value = week[column];
  return value === null ? null : Number(value);
}

function upcomingValue(entry: Upcoming, column: UpcomingColumn): SortValue {
  if (column === "dueDate") return entry.dueDate;
  if (column === "type") return entry.type === "provisao" ? "Provisão" : "Pagar";
  if (column === "payee") return entry.payee;
  if (column === "description") return entry.description;
  if (column === "situation") return situationLabel(entry.situation);
  return Number(entry.pending);
}

function Content({ home }: { home: HomeSummary }) {
  const { user } = useAuth();
  const largest = Math.max(1, ...home.cashflow.map((week) => Number(week.outflow)));
  const [weekSort, changeWeekSort] = useSort<WeekColumn>();
  const [upcomingSort, changeUpcomingSort] = useSort<UpcomingColumn>();
  const weeks = home.cashflow.map((week, order): Week => ({ ...week, order }));
  // o aviso de uma tela bloqueada para a pessoa (ou só de quem vê todas as empresas) não aparece
  const attention = home.attention.filter((item) => !user || screenAllowed(user, item.link));

  return (
    <>
      <PageHeader
        overline={`${weekday(home.today)}, ${formatDate(home.today)}`}
        title={`${greeting(new Date())}, ${user?.name.split(" ")[0]}`}
        icon={House}
        subtitle="O que precisa da sua atenção hoje e como fica o caixa nas próximas semanas."
      />

      <div className="mb-6 grid grid-cols-[repeat(auto-fit,minmax(190px,1fr))] gap-3">
        <Kpi
          label="Contas vencidas"
          value={brl(home.overdue.value)}
          detail={plural(home.overdue.count, "conta", "contas")}
          icon={TriangleAlert}
          color={home.overdue.count ? "vermelho" : "verde"}
        />
        <Kpi
          label="A pagar em 7 dias"
          value={brl(home.nextSevenDays.value)}
          detail={plural(home.nextSevenDays.count, "conta", "contas")}
          icon={CalendarDays}
          color="ambar"
        />
        {home.receivablesOpen && (
          <Kpi
            label="A receber em aberto"
            value={brl(home.receivablesOpen.value)}
            detail={plural(home.receivablesOpen.count, "título", "títulos")}
            icon={HandCoins}
            color="verde"
          />
        )}
        {home.bankBalance && (
          <Kpi
            label="Saldo nos bancos"
            value={brl(home.bankBalance.value)}
            detail={plural(home.bankBalance.count, "conta bancária", "contas bancárias")}
            icon={Landmark}
            color="azul"
          />
        )}
      </div>

      <div className="mb-6 grid grid-cols-[repeat(auto-fit,minmax(min(340px,100%),1fr))] gap-4">
        <div className={CARD}>
          <CardTitle title="Precisa da sua atenção" subtitle={plural(attention.length, "item", "itens")} />
          {attention.length ? (
            <ul>
              {attention.map((item) => {
                const [Icon, color] = ATTENTION_ICONS[item.kind];
                return (
                  <li key={item.link + item.title} className="flex items-center gap-3 border-t border-border px-5 py-3 first:border-t-0">
                    <span className={cn("grid size-8 flex-shrink-0 place-items-center rounded-[10px]", ICON_COLORS[color])}>
                      <Icon size={16} />
                    </span>
                    <div className="min-w-0 flex-1">
                      <strong className="block text-[13px]">{item.title}</strong>
                      <span className="text-xs text-muted-foreground">{item.text}</span>
                    </div>
                    <Button asChild variant="outline" size="sm">
                      <Link href={item.link}>{item.action}</Link>
                    </Button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="px-5 py-8 text-center text-sm text-muted-foreground">Tudo em dia. Nada pendente agora.</p>
          )}
        </div>

        <div className={CARD}>
          <CardTitle
            title="Fluxo de caixa previsto"
            subtitle="Saldo dos bancos hoje, somado ao que entra e sai em cada semana"
          />
          <Table>
            <TableHeader>
              <TableRow>
                <SortHead label="Semana" column="week" sort={weekSort} onSort={changeWeekSort} />
                <SortHead label="Entradas" column="inflow" sort={weekSort} onSort={changeWeekSort} numeric />
                <SortHead label="Saídas" column="outflow" sort={weekSort} onSort={changeWeekSort} numeric />
                <SortHead label="Saldo previsto" column="balance" sort={weekSort} onSort={changeWeekSort} numeric />
              </TableRow>
            </TableHeader>
            <TableBody>
              {arrange(weeks, weekSort, weekValue).map((week) => (
                <TableRow key={week.label}>
                  <TableCell className={cn(TD, "font-medium text-brand-cinza-escuro")}>{week.label}</TableCell>
                  <TableCell className={cn(TD, NUM)}>{week.inflow && Number(week.inflow) > 0 ? brl(week.inflow) : "—"}</TableCell>
                  <TableCell className={cn(TD, NUM)}>
                    {Number(week.outflow) > 0 && (
                      <span
                        className="mr-1.5 inline-block h-2 rounded-full bg-amber-500 align-middle"
                        style={{ width: `${(Number(week.outflow) / largest) * 60}px` }}
                      />
                    )}
                    {Number(week.outflow) > 0 ? brl(week.outflow) : "—"}
                    {Number(week.provision) > 0 && (
                      <span className="block text-xs text-muted-foreground">{brl(week.provision)} de provisão</span>
                    )}
                  </TableCell>
                  <TableCell className={cn(TD, NUM, "font-semibold", Number(week.balance) < 0 && "text-[#b91c1c]")}>
                    {week.balance === null ? "—" : brl(week.balance)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>

      <div className={CARD}>
        <CardTitle title="Próximos vencimentos" subtitle="Contas a pagar e provisões em aberto, da mais antiga para a mais nova" />
        {home.upcoming.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <SortHead label="Vencimento" column="dueDate" sort={upcomingSort} onSort={changeUpcomingSort} />
                <SortHead label="Tipo" column="type" sort={upcomingSort} onSort={changeUpcomingSort} />
                <SortHead label="Quem" column="payee" sort={upcomingSort} onSort={changeUpcomingSort} />
                <SortHead label="Descrição" column="description" sort={upcomingSort} onSort={changeUpcomingSort} />
                <SortHead label="Situação" column="situation" sort={upcomingSort} onSort={changeUpcomingSort} />
                <SortHead label="Em aberto" column="pending" sort={upcomingSort} onSort={changeUpcomingSort} numeric />
              </TableRow>
            </TableHeader>
            <TableBody>
              {arrange(home.upcoming, upcomingSort, upcomingValue).map((entry) => (
                <TableRow key={entry.id}>
                  <TableCell className={TD}>{formatDate(entry.dueDate)}</TableCell>
                  <TableCell className={TD}>
                    {entry.type === "provisao" ? <ProvisionTag /> : <Tag color="ambar">Pagar</Tag>}
                  </TableCell>
                  <TableCell className={cn(TD, "min-w-[140px] whitespace-normal font-semibold text-brand-cinza-escuro")}>
                    {entry.payee}
                  </TableCell>
                  <TableCell className={cn(TD, "min-w-[200px] whitespace-normal")}>
                    <Link className="hover:underline" href={`/contas-a-pagar?conta=${entry.id}`}>
                      {entry.description}
                    </Link>
                  </TableCell>
                  <TableCell className={TD}>
                    <SituationTag situation={entry.situation} />
                  </TableCell>
                  <TableCell className={cn(TD, NUM, "font-bold")}>{brl(entry.pending)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="flex items-center justify-center gap-2 px-5 py-8 text-sm text-muted-foreground">
            <FileCheck size={16} />
            Nenhuma conta em aberto.
          </p>
        )}
      </div>
    </>
  );
}

export default function HomePage() {
  const [home, setHome] = useState<HomeSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setHome(await getHome());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar o resumo");
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca inicial da tela
    void load();
  }, [load]);

  return (
    <main className="mx-auto w-full max-w-[1920px] px-6 pb-16 pt-8 lg:px-8">
      {error ? (
        <ErrorBox message={error} onRetry={load} />
      ) : home ? (
        <Content home={home} />
      ) : (
        <div className="flex justify-center p-8">
          <Spinner aria-label="Carregando" className="size-6 text-brand-cinza-escuro/70" />
        </div>
      )}
    </main>
  );
}
