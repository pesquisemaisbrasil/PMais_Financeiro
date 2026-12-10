"use client";

import "driver.js/dist/driver.css";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";
import { markTourSeen } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import {
  GENERAL_TOUR,
  TOUR_STEPS,
  autoTourOff,
  availableSteps,
  tourFor,
  tourKey,
  tourSeen,
  tourSelector,
  worthAutoOpening,
} from "@/lib/tour";

interface TourOptions {
  /** De quem é o "já vi". Sem ele, o passeio abre e não marca nada. */
  userId?: number;
  /** O passeio geral, do menu, mesmo numa tela que tem passeio próprio. */
  general?: boolean;
  /** Chamado quando o passeio fecha (concluído ou fechado no meio). */
  onDone?: () => void;
  /** Aberto sozinho: só com algo além do cabeçalho na tela (worthAutoOpening). */
  auto?: boolean;
}

let running = false;
// o que já foi marcado nesta aba: a pessoa carregada no início ainda não traz a marca nova
const markedHere = new Set<string>();

function seen(userId: number, toursSeen: readonly string[] | undefined, key: string): boolean {
  return markedHere.has(`${userId}:${key}`) || tourSeen(toursSeen, key);
}

/** O elemento visível: as abas escondidas continuam na página com o mesmo `data-tour`. */
function visible(selector: string): Element | null {
  return Array.from(document.querySelectorAll(selector)).find((element) => element.getClientRects().length > 0) ?? null;
}

/**
 * Passeio (Driver.js, licença MIT): destaca partes da tela e conta o que cada uma faz. Com o endereço da
 * tela, mostra o passeio dela; no Início, numa tela sem passeio próprio ou com `general`, o geral, do menu.
 * A biblioteca só é baixada quando o passeio abre. Abrir já marca como visto para a pessoa: recarregar a
 * página ou fechar a aba no meio não o faz voltar sozinho (ele volta pelo botão).
 */
export async function startTour(pathname?: string | null, options: TourOptions = {}): Promise<void> {
  if (running) return;
  running = true;
  let driver: typeof import("driver.js").driver;
  try {
    ({ driver } = await import("driver.js"));
  } catch {
    // sem a biblioteca (rede caiu), o botão volta a funcionar no próximo clique
    running = false;
    return;
  }
  const screen = options.general ? TOUR_STEPS : tourFor(pathname);
  const steps = availableSteps((selector) => visible(selector) !== null, screen);
  if (!steps.length || (options.auto && !worthAutoOpening(steps))) {
    running = false;
    return;
  }
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const tour = driver({
    animate: !calm,
    smoothScroll: !calm,
    allowClose: true,
    showProgress: true,
    progressText: "{{current}} de {{total}}",
    nextBtnText: "Próximo",
    prevBtnText: "Voltar",
    doneBtnText: "Concluir",
    closeBtnLabel: "Fechar o passeio",
    popoverClass: "passeio",
    stagePadding: 6,
    stageRadius: 10,
    skipMissingElement: true,
    steps: steps.map((step) => ({
      element: (step.target && visible(tourSelector(step.target))) || undefined,
      popover: { title: step.title, description: step.text, align: "start" },
    })),
    // o onDestroyed do Driver.js não é chamado quando o passeio fecha no meio da animação do passo; este sempre é
    onDestroyStarted: () => {
      tour.destroy();
      running = false;
      // o próximo passeio só depois de o Driver.js terminar de desmontar este
      if (options.onDone) window.setTimeout(options.onDone, 0);
    },
  });
  tour.drive();
  if (options.userId !== undefined) {
    const key = options.general ? GENERAL_TOUR : tourKey(pathname);
    markedHere.add(`${options.userId}:${key}`);
    // sem rede, o passeio só volta a abrir sozinho uma vez
    markTourSeen(key).catch(() => undefined);
  }
}

/**
 * Abre o passeio sozinho só para quem é novo (09/12): o geral no primeiro acesso, e o de cada tela na
 * primeira vez que a pessoa abre a tela. Se as duas estão por ver, o geral vem antes e o da tela logo
 * depois. Quem já usava o sistema tem "já viu todos" no servidor e não vê nada abrir.
 */
export function TourAutoStart() {
  const pathname = usePathname();
  const current = useRef(pathname);
  const { user } = useAuth();
  const userId = user?.id;
  const toursSeen = user?.toursSeen;
  useEffect(() => {
    current.current = pathname;
    if (userId === undefined || autoTourOff()) return;
    const key = tourKey(pathname);
    const screenPending = key !== GENERAL_TOUR && !seen(userId, toursSeen, key);
    const generalPending = !seen(userId, toursSeen, GENERAL_TOUR);
    if (!screenPending && !generalPending) return;
    const openScreen = () => {
      // a pessoa pode ter trocado de tela durante o passeio geral
      if (screenPending && current.current === pathname) void startTour(pathname, { userId, auto: true });
    };
    const first = generalPending
      ? () => void startTour(pathname, { userId, general: true, auto: true, onDone: openScreen })
      : openScreen;
    // espera o menu e a tela terminarem de aparecer (a lista chega depois dos dados), até uns 5 s
    const steps = generalPending ? TOUR_STEPS : tourFor(pathname);
    let tries = 0;
    const timer = window.setInterval(() => {
      tries += 1;
      const ready = steps.every((step) => !step.target || visible(tourSelector(step.target)));
      if (!ready && tries < 10) return;
      window.clearInterval(timer);
      first();
    }, 500);
    return () => window.clearInterval(timer);
  }, [pathname, userId, toursSeen]);
  return null;
}
