import { expect, test } from "@playwright/test";
import { signIn } from "./fixtures";
import { ofx } from "./ofx";

// A conta paga que o seed deixa pronta: R$ 450,00 em 02/04/2030, com a NF 5521, do fornecedor Ponto
// Certo, no Itaú · PPlus. As linhas do extrato são de abril de 2030, longe das datas dos outros testes.
const STATEMENT = ofx(
  ["20300403", "-450.00", "C1", "PIX ENVIADO GRAFICA PONTO CERTO"],
  ["20300404", "-18.90", "C2", "TARIFA DO MÊS"],
  ["20300405", "1234.56", "C3", "RENDIMENTO APLICACAO"],
  ["20300406", "-999.99", "C4", "PIX ENVIADO FULANO SEM LANCAMENTO"]
);

test("conciliar o extrato: aceitar a sugestão, painel da linha, NF, exceção e desfazer", async ({ page }) => {
  await signIn(page, "conciliacao@e2e.invalid");
  await page.goto("/conferencia-bancaria");
  await page.getByRole("combobox", { name: "Conta bancária" }).click();
  await page.getByRole("option", { name: "Itaú · PPlus" }).click();

  // Importa as 4 linhas: todas começam pendentes, com o selo dizendo se há lançamento provável
  await page.getByRole("button", { name: "Importar extrato" }).click();
  const importer = page.getByRole("dialog");
  await importer.getByLabel("Extrato do banco").setInputFiles({ name: "extrato-abril.ofx", mimeType: "application/x-ofx", buffer: STATEMENT });
  await importer.getByRole("button", { name: "Importar 4 linhas novas" }).click();
  await expect(page.getByText("4 linhas importadas.")).toBeVisible();
  await expect(page.getByRole("tab", { name: "Pendentes 4" })).toBeVisible();
  const graphic = page.getByRole("row", { name: /PIX ENVIADO GRAFICA PONTO CERTO/ });
  await expect(graphic).toContainText("Sugestão");
  await expect(page.getByRole("row", { name: /TARIFA DO MÊS/ })).toContainText("Sem par");
  const panel = page.getByRole("complementary", { name: "Linha escolhida" });
  const dialog = page.getByRole("dialog");

  // ---- Aceitar em lote: a janela mostra cada linha e o lançamento antes de conciliar ----
  await page.getByRole("button", { name: "Aceitar 1 sugestão" }).click();
  await expect(dialog.getByRole("row", { name: /PIX ENVIADO GRAFICA PONTO CERTO/ })).toContainText(
    "Conciliação E2E · material gráfico · Ponto Certo"
  );
  await expect(dialog).toContainText("Pagamento com NF · NF 5521");
  // o número de linhas vem com o total, e cada linha com o motivo da sugestão (revisão de 01/12)
  await expect(dialog).toContainText("valor igual");
  await dialog.getByRole("button", { name: /^Conciliar 1 linha · R\$ / }).click();
  await expect(page.getByText("1 linha conciliada.")).toBeVisible();
  await expect(graphic).toContainText("Conciliada");
  await expect(page.getByRole("button", { name: /^Aceitar / })).toHaveCount(0);

  // O painel mostra o que foi feito; Desfazer pede o motivo e a linha volta a ficar pendente
  await page.getByRole("button", { name: "PIX ENVIADO GRAFICA PONTO CERTO", exact: true }).click();
  await expect(panel).toContainText("Conciliada com");
  await panel.getByRole("button", { name: "Desfazer" }).click();
  await dialog.getByRole("button", { name: "Desfazer", exact: true }).click();
  await expect(dialog.getByText("Diga o motivo.")).toBeVisible();
  await dialog.getByLabel("Motivo *").fill("Conferir a nota");
  await dialog.getByRole("button", { name: "Desfazer", exact: true }).click();
  await expect(page.getByText("Conciliação desfeita.")).toBeVisible();
  await expect(page.getByRole("tab", { name: "Pendentes 4" })).toBeVisible();

  // ---- Uma a uma, no painel: a sugestão preenche a nota, que a pessoa confere ----
  await expect(panel.getByText("-R$ 450,00")).toBeVisible();
  const suggestion = panel.getByRole("button", { name: /Conciliação E2E · material gráfico · Ponto Certo/ });
  await expect(suggestion).toContainText("valor igual · 1 dia(s) de diferença · nome na descrição");
  await expect(suggestion).toContainText("pago em 02/04/2030");
  await expect(panel.getByRole("button", { name: "Conciliar", exact: true })).toHaveCount(0); // falta escolher
  await suggestion.click();
  await expect(suggestion).toHaveAttribute("aria-pressed", "true");
  await expect(panel.getByLabel("Número da nota *")).toHaveValue("5521");
  await panel.getByLabel("Número da nota *").fill("");
  await panel.getByRole("button", { name: "Conciliar", exact: true }).click();
  await expect(panel.getByText("Pagamento com NF pede o número e a data de emissão da nota.")).toBeVisible();
  await panel.getByLabel("Número da nota *").fill("5521");
  await panel.getByRole("button", { name: "Conciliar", exact: true }).click();
  // exato: o aviso "1 linha conciliada." do lote pode ainda estar na tela (02/12: a lista não espera
  // mais as sugestões em lote e tudo ficou mais rápido)
  await expect(page.getByText("Linha conciliada.", { exact: true })).toBeVisible();
  await expect(graphic).toContainText("Conciliação E2E · material gráfico · Pagamento com NF · NF 5521");

  // ---- Linha sem lançamento: exceção com motivo ----
  await page.getByRole("button", { name: "TARIFA DO MÊS", exact: true }).click();
  await expect(panel.getByText(/Nenhum lançamento com baixa de R\$\s18,90 até 3 dias dessa linha/)).toBeVisible();
  await panel.getByRole("button", { name: "Marcar exceção" }).click();
  await panel.getByRole("button", { name: "Confirmar exceção" }).click();
  await expect(panel.getByText("Diga o motivo da exceção.")).toBeVisible();
  await panel.getByLabel("Motivo *").fill("Tarifa do banco");
  await panel.getByRole("combobox", { name: "Classificação" }).click();
  await page.getByRole("option", { name: "Tarifa", exact: true }).click();
  await panel.getByRole("button", { name: "Confirmar exceção" }).click();
  await expect(page.getByText("Linha marcada como exceção.")).toBeVisible();
  await expect(page.getByRole("row", { name: /TARIFA DO MÊS/ })).toContainText("Exceção: Tarifa do banco · Tarifa");

  // Uma entrada sem título recebido: o painel manda para o Contas a receber, e fecha
  await page.getByRole("button", { name: "RENDIMENTO APLICACAO", exact: true }).click();
  await expect(panel.getByText(/Dê a baixa no Contas a receber ou marque a linha como exceção/)).toBeVisible();
  await panel.getByRole("button", { name: "Fechar a linha" }).click();
  await expect(panel).toHaveCount(0);

  // As abas contam e filtram
  await expect(page.getByRole("tab", { name: "Pendentes 2" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Conciliadas 1" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Exceções 1" })).toBeVisible();
  await page.getByRole("tab", { name: "Conciliadas 1" }).click();
  await expect(graphic).toBeVisible();
  await expect(page.getByRole("row", { name: /TARIFA DO MÊS/ })).toHaveCount(0);
  await page.getByRole("tab", { name: "Pendentes 2" }).click();
  await expect(page.getByRole("row", { name: /RENDIMENTO APLICACAO/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /FULANO SEM LANCAMENTO/ })).toBeVisible();

  // No celular o painel vem acima da lista, e a página não vaza para o lado
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "RENDIMENTO APLICACAO", exact: true }).click();
  await expect(panel).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});
