import { expect, test } from "@playwright/test";
import { signIn } from "./fixtures";

test("menu lateral e título: a página e a seção em que a pessoa está ficam destacadas, e o título diz Seção - Página", async ({
  page,
}) => {
  await signIn(page, "menu@e2e.invalid");
  const menu = page.getByRole("navigation", { name: "Menu principal" });
  const group = (name: string) => menu.getByRole("button", { name });
  const current = menu.locator('[aria-current="page"]');
  const title = (name: string) => page.getByRole("heading", { name, exact: true });

  // Só uma página fica marcada, e a seção dela também
  await page.goto("/contas-a-pagar");
  await expect(title("Financeiro - Contas a pagar")).toBeVisible();
  await expect(current).toHaveCount(1);
  await expect(current).toHaveText(/^Contas a pagar/);
  await expect(group("Financeiro")).toHaveAttribute("data-current", "true");
  await expect(group("Cadastros")).not.toHaveAttribute("data-current", "true");

  // Cadastros: cada lista diz o seu nome no título, e o menu marca a lista e a seção
  await group("Cadastros").click();
  await menu.getByRole("link", { name: "Fornecedores", exact: true }).click();
  await expect(title("Cadastros - Fornecedores")).toBeVisible();
  await expect(current).toHaveCount(1);
  await expect(current).toHaveText("Fornecedores");
  await expect(group("Cadastros")).toHaveAttribute("data-current", "true");
  await expect(group("Financeiro")).not.toHaveAttribute("data-current", "true");

  await menu.getByRole("link", { name: "Plano de contas", exact: true }).click();
  await expect(title("Cadastros - Plano de contas")).toBeVisible();
  await expect(current).toHaveText("Plano de contas");

  await menu.getByRole("link", { name: "Impostos retidos", exact: true }).click();
  await expect(title("Cadastros - Impostos retidos")).toBeVisible();
  await expect(current).toHaveText("Impostos retidos");
  await expect(menu.getByRole("link", { name: "Feriados", exact: true })).toHaveCount(0); // saiu do menu em 19/11

  // A seção continua destacada com o grupo recolhido: a pessoa vê em que parte do menu está
  await group("Cadastros").click();
  await expect(menu.getByRole("link", { name: "Fornecedores", exact: true })).toBeHidden();
  await expect(group("Cadastros")).toHaveAttribute("data-current", "true");

  // Relatórios
  await group("Relatórios").click();
  await expect(menu.getByRole("link", { name: "Incentivos", exact: true })).toHaveCount(0); // saiu do menu em 18/11
  // o DRE voltou ao menu em 27/11; os outros relatórios, em 10/12: nenhum fica "Em breve"
  await expect(menu.getByRole("link", { name: "DRE", exact: true })).toBeVisible();
  await expect(menu.locator('[aria-disabled="true"]')).toHaveCount(0);
  await menu.getByRole("link", { name: "Fluxo de caixa", exact: true }).click();
  await expect(title("Relatórios - Fluxo de caixa")).toBeVisible();
  await menu.getByRole("link", { name: "Resultado por projeto", exact: true }).click();
  await expect(title("Relatórios - Resultado por projeto")).toBeVisible();
  // Extrato × despesas é a aba Extrato × sistema da Conferência bancária, e só ele fica marcado
  await menu.getByRole("link", { name: "Extrato × despesas", exact: true }).click();
  await expect(title("Financeiro - Conferência bancária")).toBeVisible();
  await expect(page.getByRole("tab", { name: "Extrato × sistema" })).toHaveAttribute("aria-selected", "true");
  await expect(current).toHaveCount(1);
  await expect(current).toHaveText("Extrato × despesas");
  // trocar a aba dentro da tela troca o item marcado
  await page.getByRole("tab", { name: "Saldo do mês" }).click();
  await expect(current).toHaveText("Conferência bancária");
  await menu.getByRole("link", { name: "Relatório do projeto", exact: true }).click();
  await expect(title("Relatórios - Relatório do projeto")).toBeVisible();
  await expect(group("Relatórios")).toHaveAttribute("data-current", "true");

  // Financeiro, as outras telas (o grupo continua aberto desde o começo). Conferência bancária e
  // Divergências voltaram ao menu em 30/11 (pedido do Bruno)
  await menu.getByRole("link", { name: "Contas a receber", exact: true }).click();
  await expect(title("Financeiro - Contas a receber")).toBeVisible();
  await menu.getByRole("link", { name: "Divergências", exact: true }).click();
  await expect(title("Financeiro - Divergências")).toBeVisible();
  await menu.getByRole("link", { name: "Conferência bancária", exact: true }).click();
  await expect(title("Financeiro - Conferência bancária")).toBeVisible();

  // A explicação da tela não fica embaixo do título: aparece no "?" ao lado (pedido do Bruno, 10/12)
  await menu.getByRole("link", { name: "Divergências", exact: true }).click();
  await expect(title("Financeiro - Divergências")).toBeVisible();
  await expect(page.getByText(/Baixas que o P\+ Connect recusou/)).toHaveCount(0);
  await page.getByRole("button", { name: "Sobre esta tela" }).hover();
  await expect(page.getByRole("tooltip")).toContainText("Baixas que o P+ Connect recusou");

  // Menu recolhido: a bolinha do perfil fica alinhada com os outros botões, mostra o aviso não lido
  // no lugar do sino e abre os avisos (pedido do Bruno, 10/12)
  await page.route("**/notifications", (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify([
        { id: 1, type: "teste", title: "Aviso de teste", body: null, link: null, readAt: null, createdAt: "2026-12-10T12:00:00Z" },
      ]),
    })
  );
  await page.reload();
  await page.getByRole("button", { name: "Recolher menu" }).click();
  const profile = page.getByRole("button", { name: /Avisos, 1 não lidos$/ });
  await expect(profile).toContainText("M");
  await expect(profile.locator("svg")).toBeHidden();
  const center = async (target: typeof profile) => {
    const at = await target.boundingBox();
    return (at?.x ?? 0) + (at?.width ?? 0) / 2;
  };
  expect(Math.abs((await center(profile)) - (await center(page.getByRole("button", { name: "Sair" }))))).toBeLessThan(2);
  await profile.click();
  await expect(page.getByText("Aviso de teste")).toBeVisible();
});
