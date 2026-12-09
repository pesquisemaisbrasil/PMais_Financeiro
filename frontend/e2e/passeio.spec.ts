import { type Page, expect, test } from "@playwright/test";
import { signIn } from "./fixtures";

const OFF_KEY = "financeiro:passeio-sem-abrir-sozinho";

/** Os passeios já vistos que o servidor devolve quando o passeio abre e é marcado como visto. */
async function markedTours(page: Page, tour: string): Promise<string[]> {
  const response = await page.waitForResponse(
    (candidate) => candidate.url().endsWith("/auth/me/tours") && candidate.request().postDataJSON()?.tour === tour,
  );
  expect(response.ok()).toBe(true);
  return (await response.json()).toursSeen;
}

test("passeio: abre sozinho no primeiro acesso de quem é novo e na primeira vez em cada tela", async ({ page }) => {
  await signIn(page, "passeio@e2e.invalid");
  const tour = page.locator(".driver-popover");

  // Os navegadores de teste nascem sem passeio automático: nada abre sozinho
  await page.waitForTimeout(1500);
  await expect(tour).toHaveCount(0);

  // Primeiro acesso de quem é novo, direto numa tela: o passeio geral abre antes, e o da tela logo depois
  const general = markedTours(page, "geral");
  await page.evaluate((key) => localStorage.removeItem(key), OFF_KEY);
  await page.goto("/contas-a-pagar");
  await expect(tour).toContainText("Bem-vindo ao Financeiro");
  await expect(tour).toContainText("1 de 8");
  // abrir já marca como visto no servidor, junto da pessoa: vale em qualquer computador
  expect(await general).toEqual(["geral"]);

  // Cada passo destaca uma parte do menu, em português
  const steps = ["Menu principal", "Início", "Financeiro", "Relatórios", "Cadastros", "Avisos", "Ver o passeio de novo"];
  for (const [index, title] of steps.entries()) {
    await tour.getByRole("button", { name: "Próximo" }).click();
    await expect(tour).toContainText(title);
    await expect(tour).toContainText(`${index + 2} de 8`);
  }
  await tour.getByRole("button", { name: "Voltar" }).click();
  await expect(tour).toContainText("Avisos");
  await tour.getByRole("button", { name: "Próximo" }).click();
  const screen = markedTours(page, "/contas-a-pagar");
  await tour.getByRole("button", { name: "Concluir" }).click();

  // Fechado o geral, abre o da tela, e fechar no meio também conta como visto
  await expect(tour).toContainText("Contas a pagar");
  await expect(tour).not.toContainText("Bem-vindo ao Financeiro");
  expect(await screen).toEqual(["geral", "/contas-a-pagar"]);
  await tour.getByRole("button", { name: "Fechar o passeio" }).click();
  await expect(tour).toHaveCount(0);

  // Indo e voltando pelo menu, nada abre de novo: a marca já vale nesta aba
  const menu = page.getByRole("navigation", { name: "Menu principal" });
  await menu.getByRole("link", { name: "Início", exact: true }).click();
  await expect(page.getByRole("heading", { name: /^(Bom dia|Boa tarde|Boa noite), / })).toBeVisible();
  await menu.getByRole("link", { name: /^Contas a pagar/ }).click();
  await page.waitForTimeout(1500);
  await expect(tour).toHaveCount(0);

  // Recarregado, também não (o navegador não guarda nada: a marca vem do servidor)
  await page.reload();
  await page.waitForTimeout(1500);
  await expect(tour).toHaveCount(0);

  // O botão do menu revê o passeio quando a pessoa quiser
  await page.goto("/");
  await page.getByRole("button", { name: "Conhecer o sistema" }).click();
  await expect(tour).toContainText("Bem-vindo ao Financeiro");
  await tour.getByRole("button", { name: "Fechar o passeio" }).click();
  await expect(tour).toHaveCount(0);
});

// O botão "Conhecer o sistema" mostra o passeio da tela em que a pessoa está.
const SCREENS = [
  { path: "/contas-a-pagar", first: "Contas a pagar", minimum: 5 },
  { path: "/contas-a-receber", first: "Contas a receber", minimum: 4 },
  { path: "/conferencia-bancaria", first: "Conferência bancária", minimum: 3 },
  { path: "/conferencia-connect", first: "Conferência do Connect", minimum: 2 },
  { path: "/divergencias", first: "Divergências", minimum: 2 },
  { path: "/cadastros", first: "Cadastros", minimum: 3 },
  { path: "/relatorios/projeto", first: "Relatório do projeto", minimum: 2 },
  { path: "/incentivos", first: "Incentivos", minimum: 3 },
  // só admin e super admin (o usuário deste teste é super admin)
  { path: "/acessos", first: "Acessos", minimum: 2 },
  { path: "/demandas", first: "Demandas", minimum: 2 },
];

test("passeio de cada tela: o botão do menu explica a tela aberta, passo a passo, e não mexe no passeio geral", async ({
  page,
}) => {
  // outro usuário: o código do autenticador do teste anterior ainda não vale de novo (janela de 30 s)
  await signIn(page, "passeio-telas@e2e.invalid");
  const tour = page.locator(".driver-popover");

  // Quem já usava o sistema já viu todos: mesmo com o passeio automático ligado, nada abre sozinho
  await page.evaluate((key) => localStorage.removeItem(key), OFF_KEY);
  await page.reload();
  await expect(page.getByRole("button", { name: "Conhecer o sistema" })).toBeVisible();
  await page.waitForTimeout(1500);
  await expect(tour).toHaveCount(0);

  for (const screen of SCREENS) {
    await page.goto(screen.path);
    await expect(page.locator('[data-tour="tela"]')).toBeVisible();
    await page.waitForLoadState("networkidle");
    if (screen === SCREENS[0]) {
      // quem já viu todos: o passeio da tela também não abre sozinho
      await page.waitForTimeout(1500);
      await expect(tour).toHaveCount(0);
    }

    await page.getByRole("button", { name: "Conhecer o sistema" }).click();
    await expect(tour, screen.path).toContainText(screen.first);
    await expect(tour, screen.path).not.toContainText("Bem-vindo ao Financeiro");

    // anda até o fim: o botão Concluir só aparece no último passo
    const progress = (await tour.textContent())?.match(/(\d+) de (\d+)/);
    const total = Number(progress?.[2]);
    expect(total, `${screen.path}: passos na tela`).toBeGreaterThanOrEqual(screen.minimum);
    for (let step = 1; step < total; step += 1) {
      await tour.getByRole("button", { name: "Próximo" }).click();
      await expect(tour, screen.path).toContainText(`${step + 1} de ${total}`);
    }
    await tour.getByRole("button", { name: "Concluir" }).click();
    await expect(tour, screen.path).toHaveCount(0);
  }

  // No Início, o botão continua mostrando o passeio geral
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /^(Bom dia|Boa tarde|Boa noite), / })).toBeVisible();
  await page.getByRole("button", { name: "Conhecer o sistema" }).click();
  await expect(tour).toContainText("Bem-vindo ao Financeiro");
  await expect(tour).toContainText("1 de 8");
  await tour.getByRole("button", { name: "Fechar o passeio" }).click();
});
