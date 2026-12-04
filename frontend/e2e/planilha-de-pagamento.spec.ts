import { expect, test } from "@playwright/test";
import { TOTP_SECRET, signIn, totp } from "./fixtures";

/** O mesmo código do autenticador não vale duas vezes: espera a próxima janela de 30 s. */
async function nextAuthenticatorCode(): Promise<string> {
  const used = totp(TOTP_SECRET);
  while (totp(TOTP_SECRET) === used) await new Promise((resolve) => setTimeout(resolve, 1000));
  return totp(TOTP_SECRET);
}

// Planilha de pagamento da conta Do Connect (fase 3): a chave Pix completa vem do Connect (simulado) na hora e só
// existe no arquivo baixado. A conta é de 2030 (backend/scripts/seed_e2e.py), achada pelo valor.
test("planilha de pagamento: pede o código do autenticador e baixa o arquivo da conta Do Connect", async ({ page }) => {
  test.setTimeout(90_000); // espera a próxima janela do autenticador
  await signIn(page, "planilha@e2e.invalid");
  await page.goto("/contas-a-pagar?modo=tudo"); // todos os períodos, como o link da busca geral
  await page.getByLabel("Buscar conta, fornecedor, NF, projeto ou valor").fill("321,45");
  const row = page.getByRole("row", { name: /2 entrevistadores/ });
  await row.getByRole("button", { name: "Baixar planilha de pagamento" }).click();

  const dialog = page.getByRole("dialog", { name: "Baixar planilha de pagamento" });
  await expect(dialog).toContainText("A planilha traz a chave Pix completa de cada pessoa");
  await expect(dialog).toContainText("pagamento em 10/05/2030");
  // sem o código, não baixa
  await expect(dialog.getByRole("button", { name: "Baixar planilha" })).toBeDisabled();

  // caso negado: código errado não baixa nada
  await dialog.getByLabel("Código do autenticador *").fill("000000");
  await dialog.getByRole("button", { name: "Baixar planilha" }).click();
  await expect(dialog.getByText("Código de verificação inválido")).toBeVisible();

  await dialog.getByLabel("Código do autenticador *").fill(await nextAuthenticatorCode());
  const download = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "Baixar planilha" }).click();
  expect((await download).suggestedFilename()).toBe("pagamento-PRJ-1804-2030-05-10.xlsx");
  await expect(dialog).toBeHidden();
  await expect(page.getByText("Planilha de pagamento baixada.")).toBeVisible();
});
