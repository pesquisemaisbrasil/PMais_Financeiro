import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./fixtures";

// Pedidos da reunião de 04/12/2026 com o financeiro (docs/transcricoes/2026-12-04-revisao-e-testes-do-financeiro.md).

async function choose(page: Page, label: string, option: string | RegExp) {
  await page.getByRole("dialog").getByRole("combobox", { name: label }).click();
  await page.getByRole("option", { name: option }).click();
}

test("rateio: um pagamento só, que abre a parte de cada projeto e mostra só a do projeto procurado; Todas numa página", async ({
  page,
}) => {
  await signIn(page, "reuniao-04-12@e2e.invalid");
  await page.goto("/contas-a-pagar");
  await page.getByRole("combobox", { name: "Visão por período" }).click();
  await page.getByRole("option", { name: "Tudo" }).click();

  // Uma nota de R$ 1.000,00 rateada entre dois projetos, sem escolher o projeto de cima
  await page.getByRole("button", { name: "Nova conta a pagar" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Vencimento *").fill("2031-06-17");
  // A competência segue o vencimento (Mais informações) até a pessoa mudar
  await form.getByText("Mais informações (documento, código de barras, competência…)").click();
  await expect(form.getByLabel("Competência")).toHaveValue("06/2031");
  await form.getByLabel("Valor principal (R$) *").fill("1.000,00");
  await choose(page, "Fornecedor *", /Exata/);
  await choose(page, "Forma de pagamento *", "Pix");
  await form.getByText("Colar várias linhas da planilha").click();
  await form.getByLabel("Linhas coladas da planilha").fill("1804 600,00\n1790 400,00");
  await form.getByRole("button", { name: "Passar para os campos" }).click();
  await expect(form.getByText(/A divisão fecha com o valor da conta/)).toBeVisible();
  await choose(page, "Unidade *", /Consumo SP · PPlus/);
  await choose(page, "Centro de custo *", "Administrativo");
  await choose(page, "Plano de contas *", /Serviços de terceiros/);
  await form.getByLabel("Descrição *").fill("Nota rateada da reunião");
  await form.getByRole("button", { name: "Lançar conta" }).click();
  await expect(form).toBeHidden();

  // Sem procurar projeto: uma linha só, com o valor inteiro, e a seta abre a parte de cada projeto
  const search = page.getByLabel("Buscar conta, fornecedor, NF, projeto ou valor");
  await search.fill("Nota rateada da reunião");
  const row = page.getByRole("row", { name: /Nota rateada da reunião/ });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("PRJ-1804, PRJ-1790");
  await expect(row).toContainText(/R\$\s1\.000,00/);
  await row.getByRole("button", { name: "Mostrar o rateio" }).click();
  const panel = page.getByRole("cell").filter({ hasText: /rateado entre 2 projetos/ });
  await expect(panel).toContainText(/Um pagamento só de R\$\s1\.000,00/);
  await expect(panel.getByRole("row", { name: /PRJ-1804/ })).toContainText(/R\$\s600,00/);
  await expect(panel.getByRole("row", { name: /PRJ-1790/ })).toContainText(/R\$\s400,00/);

  // A tabela do painel ordena pelo título da coluna, como as outras
  await panel.getByRole("button", { name: "Parte no valor" }).click();
  await expect(panel.getByRole("row").nth(1)).toContainText("PRJ-1790");

  // Procurando o 1790: a linha mostra só a parte dele; o painel, todos os projetos, com o procurado em destaque
  await search.fill("1790");
  await expect(row).toContainText(/R\$\s400,00/);
  await expect(row).toContainText(/de R\$\s1\.000,00/);
  await expect(row).toContainText("rateio entre 2 projetos");
  await expect(row).not.toContainText("PRJ-1804");
  const part = page.getByRole("cell").filter({ hasText: /Em destaque, o projeto procurado/ });
  await expect(part.getByRole("row", { name: /PRJ-1790/ })).toContainText("procurado");
  await expect(part.getByRole("row", { name: /PRJ-1790/ })).toContainText(/R\$\s400,00/);
  await expect(part.getByRole("row", { name: /PRJ-1804/ })).not.toContainText("procurado");
  await row.getByRole("button", { name: "Esconder o rateio" }).click();
  await expect(part).toHaveCount(0);

  // A baixa é da conta inteira, e a janela diz isso
  await row.getByRole("button", { name: "Dar baixa" }).click();
  const paying = page.getByRole("dialog", { name: "Dar baixa" });
  await expect(paying).toContainText(
    /Conta com rateio entre 2 projetos: a baixa é da conta inteira \(R\$\s1\.000,00 pendente\), não só da parte do PRJ-1790 \(R\$\s400,00\)/
  );
  await page.keyboard.press("Escape");
  await expect(paying).toBeHidden();

  // Todas numa página só: a paginação some, e a escolha fica depois do F5
  await search.fill("");
  const pages = page.getByRole("navigation", { name: "Paginação" });
  await expect(pages).toBeVisible();
  await page.getByRole("combobox", { name: "Contas por página" }).click();
  await page.getByRole("option", { name: "Todas" }).click();
  await expect(pages).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("combobox", { name: "Contas por página" })).toHaveText("Todas");
});

test("conta a receber nova: vem a empresa do filtro e a competência segue o vencimento até ser mudada", async ({ page }) => {
  await signIn(page, "reuniao-04-12-receber@e2e.invalid");
  await page.goto("/contas-a-receber");
  await page.getByRole("combobox", { name: "Empresa", exact: true }).click();
  await page.getByRole("option", { name: "PPlus" }).click();

  await page.getByRole("button", { name: "Nova conta a receber" }).click();
  const form = page.getByRole("dialog");
  await expect(form.getByRole("combobox", { name: "Empresa *" })).toHaveText(/PPlus/);

  await form.getByLabel("Vencimento *").fill("2031-03-15");
  await expect(form.getByLabel("Competência")).toHaveValue("03/2031");
  // Antecipar pelo aviso de dia não útil também leva a competência: 01/03/2031 é sábado
  await form.getByLabel("Vencimento *").fill("2031-03-01");
  await expect(form.getByLabel("Competência")).toHaveValue("03/2031");
  await form.getByRole("button", { name: "Antecipar para sex 28/02" }).click();
  await expect(form.getByLabel("Competência")).toHaveValue("02/2031");
  // Mudada à mão, a competência fica
  await form.getByLabel("Competência").fill("05/2031");
  await form.getByLabel("Vencimento *").fill("2031-04-10");
  await expect(form.getByLabel("Competência")).toHaveValue("05/2031");
  await form.getByRole("button", { name: "Cancelar" }).click();
  await expect(form).toBeHidden();

  // Sem filtro de empresa e sem a Pesquise+ nos dados de teste, a pessoa escolhe
  await page.getByRole("combobox", { name: "Empresa", exact: true }).click();
  await page.getByRole("option", { name: "Todas as empresas" }).click();
  await page.getByRole("button", { name: "Nova conta a receber" }).click();
  await expect(page.getByRole("dialog").getByRole("combobox", { name: "Empresa *" })).toHaveText("Selecione");
});
