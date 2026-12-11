"use client";

import { ChevronDown, Compass, LogOut, MessageSquarePlus, PanelLeftClose, PanelLeftOpen, SquarePen } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { DemandDialog } from "@/components/DemandDialog";
import { FeedbackDialog } from "@/components/FeedbackDialog";
import { NotificationsBell } from "@/components/NotificationsBell";
import { TourAutoStart, startTour } from "@/components/ProductTour";
import { useScreenTabs } from "@/components/ScreenTabs";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ROLE_LABELS, initialsOf, isAdmin, isSuperAdmin, screenAllowed } from "@/lib/access";
import { getHome } from "@/lib/api";
import { DemoResetButton } from "@/components/Demo";
import { useAuth } from "@/lib/auth-context";
import { DEMO, DEV_EMAIL } from "@/lib/demo/client";
import { publicAsset } from "@/lib/basePath";
import { NAV, groupOpen, isActive } from "@/lib/nav";
import { PAYABLES_CHANGED } from "@/lib/payables";
import { cn } from "@/lib/utils";

// Como o menu do P+ Connect: branco, com o item da página atual em azul chapado.
const ROW =
  "relative flex items-center gap-2.5 whitespace-nowrap rounded-xl px-3 py-[9px] text-sm font-medium transition-colors";
// A página em que a pessoa está: azul cheio. A seção dela (o grupo) fica com o texto azul, aberta ou não.
const ROW_ACTIVE = "bg-brand-azul-deep text-white shadow-sm";
const ROW_IDLE = "text-brand-cinza-escuro/70 hover:bg-muted hover:text-brand-cinza-escuro";
const GROUP_CURRENT = "font-semibold text-brand-azul-deep";


const COLLAPSED_KEY = "financeiro:menu-recolhido";
// Tempo para o segundo clique do duplo clique (abrir noutra aba).
const DOUBLE_CLICK_MS = 300;

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

/** Menu recolhido só tem o ícone: o nome aparece ao passar o mouse e ao focar pelo teclado. */
function Hint({ show, label, children }: { show: boolean; label: string; children: React.ReactElement }) {
  if (!show) return children;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

export function Sidebar() {
  const { user, logout } = useAuth();
  const pathname = usePathname();
  const params = useSearchParams();
  const aba = params.get("aba");
  const [badge, setBadge] = useState(0);
  const [sending, setSending] = useState(false);
  const [demanding, setDemanding] = useState(false);
  // Só existe depois do login, sempre no navegador: ler aqui não diverge do servidor.
  const [collapsed, setCollapsed] = useState(readCollapsed);
  // Começa com o grupo da tela atual aberto; na primeira visita, o Financeiro.
  const [open, setOpen] = useState<string[]>(() => {
    const current = NAV.find((entry) => entry.children?.some((leaf) => isActive(leaf.href, pathname, aba)));
    return [current?.id ?? "financeiro"];
  });

  // Clique simples troca a tela da aba atual; dois cliques abrem a tela noutra aba (abas como no VS Code). O clique
  // simples espera um instante para saber se vem o segundo, senão a aba atual já teria trocado de tela.
  const router = useRouter();
  const tabs = useScreenTabs();
  const clickTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(clickTimer.current), []);
  function menuLink(href: string) {
    return {
      onClick: (event: React.MouseEvent) => {
        // Ctrl/Shift/Cmd + clique: o navegador abre noutra janela, como sempre
        if (!tabs || event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
        event.preventDefault();
        window.clearTimeout(clickTimer.current);
        // pelo teclado (Enter) não há segundo clique a esperar
        if (event.detail === 0) router.push(href);
        else if (event.detail === 1) clickTimer.current = window.setTimeout(() => router.push(href), DOUBLE_CLICK_MS);
      },
      onDoubleClick: (event: React.MouseEvent) => {
        if (!tabs) return;
        event.preventDefault();
        window.clearTimeout(clickTimer.current);
        tabs.openInNewTab(href);
      },
    };
  }

  useEffect(() => {
    function load() {
      getHome().then(
        (home) => setBadge(home.payablesBadge),
        () => {
          // sem o contador o menu continua funcionando
        }
      );
    }
    load();
    window.addEventListener(PAYABLES_CHANGED, load);
    return () => window.removeEventListener(PAYABLES_CHANGED, load);
  }, []);

  function setCollapsedTo(next: boolean) {
    setCollapsed(next);
    try {
      localStorage.setItem(COLLAPSED_KEY, next ? "1" : "0");
    } catch {
      // sem armazenamento o menu só não lembra da escolha
    }
  }

  // Ctrl+B / ⌘B recolhe e abre o menu em qualquer tela, como no VS Code. Com Shift fica o atalho do navegador.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "b") {
        event.preventDefault();
        setCollapsedTo(!collapsed);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  /** Menu recolhido: clicar num grupo expande o menu já com o grupo aberto. */
  function clickGroup(id: string) {
    if (collapsed) {
      setCollapsedTo(false);
      setOpen((ids) => (ids.includes(id) ? ids : [...ids, id]));
      return;
    }
    setOpen((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]));
  }

  if (!user) return null;

  const initials = initialsOf(user.name);
  const avatar = (
    <Avatar className="size-[34px]">
      <AvatarFallback className="bg-brand-azul-deep/10 text-xs font-bold text-brand-azul-deep">{initials}</AvatarFallback>
    </Avatar>
  );
  const toggleLabel = collapsed ? "Expandir menu" : "Recolher menu";
  // As solicitações só existem na demonstração (vão para a função do Netlify do site).
  const isDev = DEMO && user.email === DEV_EMAIL;
  const query = params.toString();

  return (
    <aside
      className={cn(
        "flex w-full flex-shrink-0 flex-col self-start border-b border-border bg-card md:sticky md:top-[var(--faixa,0px)] md:h-[calc(100vh-var(--faixa,0px))] md:border-b-0 md:border-r",
        collapsed ? "md:w-16" : "md:w-64"
      )}
    >
      <div
        className={cn(
          "flex min-h-16 items-center gap-2.5 border-b border-border px-5 py-[18px]",
          collapsed && "md:justify-center md:px-0"
        )}
      >
        <div className={cn("flex items-center gap-2.5", collapsed && "md:hidden")}>
          <Image src={publicAsset("/logo.png")} alt="P+ Financeiro" width={83} height={30} className="h-[30px] w-[83px] shrink-0 object-contain" priority />
          <span className="border-l border-border pl-2.5 text-[11px] font-semibold uppercase tracking-[.08em] text-muted-foreground">
            Financeiro
          </span>
        </div>
        <Hint show label={`${toggleLabel} (Ctrl+B)`}>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={toggleLabel}
            aria-expanded={!collapsed}
            aria-keyshortcuts="Control+B Meta+B"
            className={cn("hidden text-brand-cinza-escuro/60 md:inline-flex", !collapsed && "ml-auto")}
            onClick={() => setCollapsedTo(!collapsed)}
          >
            {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </Button>
        </Hint>
      </div>

      <nav
        className={cn("flex flex-1 flex-col gap-0.5 overflow-y-auto px-3 py-3.5", collapsed && "md:px-2")}
        aria-label="Menu principal"
        data-tour="menu"
      >
        <p
          className={cn(
            "px-3 pb-2 pt-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground",
            collapsed && "md:hidden"
          )}
        >
          Menu
        </p>
        {NAV.filter(
          (entry) =>
            (!entry.devOnly || isDev) &&
            (!entry.adminOnly || (!DEMO && isAdmin(user.role))) &&
            (!entry.superOnly || (!DEMO && isSuperAdmin(user.role))) &&
            (!entry.href || screenAllowed(user, entry.href)) &&
            // grupo com todas as telas bloqueadas some inteiro, mesmo com itens "Em breve"
            groupOpen(entry, (href) => screenAllowed(user, href))
        ).map((entry) => {
          const Icon = entry.icon;
          if (!entry.children) {
            const active = isActive(entry.href, pathname, aba);
            return (
              <Hint key={entry.id} show={collapsed} label={entry.label}>
                <Link
                  href={entry.href ?? "/"}
                  {...menuLink(entry.href ?? "/")}
                  data-tour={`menu-${entry.id}`}
                  aria-label={entry.label}
                  aria-current={active ? "page" : undefined}
                  className={cn(ROW, collapsed && "md:justify-center md:px-0", active ? ROW_ACTIVE : ROW_IDLE)}
                >
                  <Icon size={16} strokeWidth={2} />
                  <span className={cn(collapsed && "md:hidden")}>{entry.label}</span>
                </Link>
              </Hint>
            );
          }
          const expanded = open.includes(entry.id) && !collapsed;
          const hasCurrent = entry.children.some((leaf) => isActive(leaf.href, pathname, aba));
          const pending = !expanded && !collapsed && badge > 0 && entry.children.some((leaf) => leaf.counted);
          return (
            <Collapsible key={entry.id} open={expanded} onOpenChange={() => clickGroup(entry.id)}>
              <Hint show={collapsed} label={entry.label}>
                <CollapsibleTrigger asChild>
                  <Button
                    variant="ghost"
                    aria-label={entry.label}
                    data-tour={`menu-${entry.id}`}
                    data-current={hasCurrent ? "true" : undefined}
                    className={cn(
                      ROW,
                      "h-auto w-full justify-start hover:bg-muted",
                      collapsed && "md:justify-center md:px-0",
                      hasCurrent ? GROUP_CURRENT : "text-brand-cinza-escuro/70 hover:text-brand-cinza-escuro"
                    )}
                  >
                    <Icon size={16} strokeWidth={2} />
                    <span className={cn(collapsed && "md:hidden")}>{entry.label}</span>
                    {pending && (
                      <span
                        title={badge === 1 ? "1 pendência" : `${badge} pendências`}
                        className="ml-auto size-2 rounded-full bg-[#f59e0b]"
                      />
                    )}
                    <ChevronDown
                      size={14}
                      className={cn(
                        pending ? "ml-1" : "ml-auto",
                        expanded && "rotate-180",
                        collapsed && "md:hidden"
                      )}
                    />
                  </Button>
                </CollapsibleTrigger>
              </Hint>
              <CollapsibleContent className="flex flex-col gap-0.5 pb-1 pt-0.5">
                {entry.children.filter((leaf) => !leaf.href || screenAllowed(user, leaf.href)).map((leaf) => {
                  if (!leaf.href) {
                    return (
                      <span
                        key={leaf.label}
                        aria-disabled="true"
                        className="flex items-center gap-2.5 whitespace-nowrap rounded-xl py-[7px] pl-9 pr-2 text-[13px] text-muted-foreground/70"
                      >
                        {leaf.label}
                        <span className="ml-auto rounded-full bg-muted px-1.5 text-[10px] leading-4">Em breve</span>
                      </span>
                    );
                  }
                  const active = isActive(leaf.href, pathname, aba);
                  return (
                    <Link
                      key={leaf.href}
                      href={leaf.href}
                      {...menuLink(leaf.href)}
                      aria-current={active ? "page" : undefined}
                      className={cn(ROW, "py-[7px] pl-9 text-[13px]", active ? ROW_ACTIVE : ROW_IDLE)}
                    >
                      {leaf.label}
                      {leaf.counted && badge > 0 && (
                        <span
                          title={badge === 1 ? "1 pendência" : `${badge} pendências`}
                          className={cn(
                            "ml-auto rounded-full px-[7px] text-[11px] font-bold leading-[18px]",
                            active ? "bg-white/25 text-white" : "bg-[#fef3c7] text-[#b45309]"
                          )}
                        >
                          {badge}
                        </span>
                      )}
                    </Link>
                  );
                })}
              </CollapsibleContent>
            </Collapsible>
          );
        })}
        {/* Abrir demanda: logo abaixo do Acessos, para todos (Bruno, 19/11/2026). Na demonstração é o
            Enviar solicitação, lá embaixo. */}
        {!DEMO && (
          <Hint show={collapsed} label="Abrir demanda">
            <Button
              variant="ghost"
              aria-label="Abrir demanda"
              className={cn(ROW, "h-auto w-full justify-start", collapsed && "md:justify-center md:px-0", ROW_IDLE)}
              onClick={() => setDemanding(true)}
            >
              <SquarePen size={16} strokeWidth={2} />
              <span className={cn(collapsed && "md:hidden")}>Abrir demanda</span>
            </Button>
          </Hint>
        )}
      </nav>

      <div className={cn("border-t border-border p-3", collapsed && "md:px-2")}>
        <DemoResetButton compact={collapsed} />
        <div className={cn("flex items-center gap-2.5 p-1", collapsed && "md:justify-center md:px-0")}>
          {/* menu recolhido: a bolinha do perfil vira o botão dos avisos (abaixo), sem o sino ao lado */}
          <span className={cn(collapsed && "md:hidden")}>{avatar}</span>
          <div className={cn("min-w-0 flex-1", collapsed && "md:hidden")}>
            <p className="truncate text-[13px] font-semibold text-brand-cinza-escuro">{user.name}</p>
            <p className="truncate text-xs text-muted-foreground">{ROLE_LABELS[user.role] ?? user.role}</p>
          </div>
          <span data-tour="avisos">
            <NotificationsBell avatar={collapsed ? avatar : undefined} label={collapsed ? user.name : undefined} />
          </span>
        </div>
        {DEMO && (
          <Hint show={collapsed} label="Enviar solicitação">
            <Button
              variant="ghost"
              aria-label="Enviar solicitação"
              className={cn(
                "mt-1 w-full justify-start gap-3 rounded-xl px-3 text-brand-cinza-escuro/70 hover:text-brand-azul-deep",
                collapsed && "md:justify-center md:px-0"
              )}
              onClick={() => setSending(true)}
            >
              <MessageSquarePlus size={16} />
              <span className={cn(collapsed && "md:hidden")}>Enviar solicitação</span>
            </Button>
          </Hint>
        )}
        <Hint show={collapsed} label="Conhecer o sistema">
          <Button
            variant="ghost"
            aria-label="Conhecer o sistema"
            data-tour="passeio"
            className={cn(
              "mt-1 w-full justify-start gap-3 rounded-xl px-3 text-brand-cinza-escuro/70 hover:text-brand-azul-deep",
              collapsed && "md:justify-center md:px-0"
            )}
            onClick={() => void startTour(pathname, { userId: user.id })}
          >
            <Compass size={16} />
            <span className={cn(collapsed && "md:hidden")}>Conhecer o sistema</span>
          </Button>
        </Hint>
        <Hint show={collapsed} label="Sair">
          <Button
            variant="ghost"
            aria-label="Sair"
            className={cn(
              "mt-1 w-full justify-start gap-3 rounded-xl px-3 text-brand-cinza-escuro/70 hover:text-red-600",
              collapsed && "md:justify-center md:px-0"
            )}
            onClick={logout}
          >
            <LogOut size={16} />
            <span className={cn(collapsed && "md:hidden")}>Sair</span>
          </Button>
        </Hint>
      </div>
      <TourAutoStart />
      {demanding && <DemandDialog page={`${pathname}${query ? `?${query}` : ""}`} onClose={() => setDemanding(false)} />}
      {sending && (
        <FeedbackDialog
          page={`${pathname}${query ? `?${query}` : ""}`}
          sender={user.name}
          onClose={() => setSending(false)}
        />
      )}
    </aside>
  );
}
