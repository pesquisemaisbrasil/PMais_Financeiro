import { expect, test } from "@playwright/test";
import { signIn } from "./fixtures";

// O projeto do P+ Connect (ADR 0031, 02/12): chega com o que tem lá (backend/scripts/seed_e2e.py, PRJ-2001, sem
// empresa desde 04/12), não se altera aqui e tem o cadastro completado no Financeiro (cliente, unidade e centro
// de custo); a unidade escolhida dá a empresa.
test("Projetos: o do Connect tem etiqueta e filtro, fica travado e se completa aqui", async ({ page }) => {
  await signIn(page, "projetos-connect@e2e.invalid");
  await page.goto("/cadastros?aba=projects");

  // o filtro de origem fica dentro do quadro da lista (02/12: passava da borda direita)
  const originBox = await page.getByRole("combobox", { name: /^Origem:/ }).boundingBox();
  const listBox = await page.locator('[data-tour="lista"]').boundingBox();
  expect(originBox!.x + originBox!.width).toBeLessThanOrEqual(listBox!.x + listBox!.width);

  // o filtro de origem separa o do Connect dos cadastrados aqui; "completar cadastro" é só a etiqueta (02/12)
  await page.getByRole("combobox", { name: /^Origem:/ }).click();
  await expect(page.getByRole("option")).toHaveText(["Todas as origens", "Do Connect", "Do Financeiro"]);
  await page.getByRole("option", { name: "Do Connect", exact: true }).click();
  const row = page.getByRole("row", { name: /Estudo do Connect E2E/ });
  await expect(row).toContainText("Do Connect");
  await expect(row).toContainText("Completar cadastro");
  await expect(row).not.toContainText("PPlus"); // chega sem empresa (04/12)
  await expect(page.getByRole("row", { name: /Do Financeiro/ })).toHaveCount(0);

  // na edição, o que veio do Connect aparece e não se altera; não há Excluir
  await row.getByRole("button", { name: "Editar PRJ-2001" }).click();
  const dialog = page.getByRole("dialog");
  const facts = dialog.getByRole("region", { name: "Vem do P+ Connect" });
  await expect(facts).toContainText("PRJ-2001");
  await expect(facts).toContainText("Cliente Exemplo (CLX)");
  await expect(facts).toContainText("R$ 12.000,00");
  // a empresa não vem do Connect (04/12): não fica no quadro, a dica da unidade diz de onde ela sai
  await expect(facts).not.toContainText("Empresa");
  await expect(dialog.getByText("A empresa do projeto sai da unidade escolhida.")).toBeVisible();
  await expect(dialog.getByLabel("Código *")).toBeDisabled();
  await expect(dialog.getByLabel("Nome *")).toBeDisabled();
  await expect(dialog.getByRole("button", { name: "Excluir" })).toHaveCount(0);

  // caso negado: sem cliente, unidade e centro de custo não salva
  await dialog.getByRole("button", { name: "Salvar" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Falta preencher: unidade, cliente, centro de custo.");

  // completa o cadastro: qualquer unidade serve, e ela dá a empresa do projeto
  await dialog.getByRole("combobox", { name: "Unidade *" }).click();
  await expect(page.getByRole("option", { name: /Matriz · MC/ })).toHaveCount(1);
  await page.getByRole("option", { name: /Consumo SP · PPlus/ }).click();
  await expect(dialog.getByText("O projeto fica na empresa da unidade: PPlus.")).toBeVisible();
  await dialog.getByRole("combobox", { name: "Cliente *" }).click();
  await page.getByRole("option", { name: /Alfa Pesquisas/ }).click();
  await dialog.getByRole("combobox", { name: "Centro de custo *" }).click();
  await page.getByRole("option", { name: /Campo/ }).first().click();
  await dialog.getByRole("button", { name: "Salvar" }).click();
  await expect(dialog).toBeHidden();

  // completo, perde a etiqueta "Completar cadastro" e continua com a do Connect
  const done = page.getByRole("row", { name: /Estudo do Connect E2E/ });
  await expect(done).toContainText("Do Connect");
  await expect(done).toContainText("PPlus"); // a empresa da unidade escolhida
  await expect(done).not.toContainText("Completar cadastro");
});

// Relatório do projeto (02/12, pedido do Bruno): o mesmo filtro de origem de Cadastros
test("Relatório do projeto: o filtro de origem separa os do Connect", async ({ page }) => {
  // outra pessoa: o mesmo código do autenticador não vale duas vezes na mesma janela de 30 s
  await signIn(page, "relatorio-origem@e2e.invalid");
  await page.goto("/relatorios/projeto");
  const fromConnect = page.getByRole("link", { name: "Abrir o relatório de PRJ-2001" });
  const fromHere = page.getByRole("link", { name: "Abrir o relatório de PRJ-1804" });
  await expect(fromConnect).toBeVisible();
  await expect(fromHere).toBeVisible();

  await page.getByRole("combobox", { name: /^Origem:/ }).click();
  await page.getByRole("option", { name: "Do Connect", exact: true }).click();
  await expect(fromConnect).toBeVisible();
  await expect(fromHere).toHaveCount(0);

  await page.getByRole("combobox", { name: /^Origem:/ }).click();
  await page.getByRole("option", { name: "Do Financeiro", exact: true }).click();
  await expect(fromHere).toBeVisible();
  await expect(fromConnect).toHaveCount(0);

  // a busca junto com o filtro: o do Connect não aparece em "Do Financeiro"
  await page.getByLabel("Buscar projeto pelo número ou nome").fill("2001");
  await expect(page.getByText("Nenhum projeto com essa busca ou esse filtro.")).toBeVisible();
});
