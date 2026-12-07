import { expect, test, type Page } from "@playwright/test";
import { TOTP_SECRET, signIn, totp } from "./fixtures";

/** O mesmo código do autenticador não vale duas vezes: espera a próxima janela de 30 s. */
async function nextAuthenticatorCode(): Promise<string> {
  const used = totp(TOTP_SECRET);
  while (totp(TOTP_SECRET) === used) await new Promise((resolve) => setTimeout(resolve, 1000));
  return totp(TOTP_SECRET);
}

/** A conta Do Connect de R$ 37,90 já paga por um Pix que o Connect (simulado) aplicou (seed_e2e.py: seed_undo_payment). */
async function openPayments(page: Page) {
  await page.goto("/contas-a-pagar?modo=tudo"); // todos os períodos: a conta é de 2030
  await page.getByLabel("Buscar conta, fornecedor, NF, projeto ou valor").fill("37,90");
  await page.getByRole("row", { name: /1 entrevistador/ }).getByRole("button", { name: "Ver detalhes" }).click();
  const detail = page.getByRole("dialog");
  await detail.getByRole("tab", { name: /^Baixas/ }).click();
  return detail;
}

// Desfazer baixa pelo P+ Connect (fase 4, Q4). Regra provisória até a Q71 (Vivi): só admin, com o código do
// autenticador. O estorno daqui não existe na conta Do Connect: ele não desfaria a baixa lá.
test("desfazer baixa: quem não é admin vê o estado no Connect, mas não desfaz nem estorna", async ({ page }) => {
  await signIn(page, "desfazer-usuario@e2e.invalid");
  const detail = await openPayments(page);
  await expect(detail.getByText("Baixa aplicada no Connect")).toBeVisible();
  await expect(detail.getByText("Estas baixas foram dadas no P+ Connect.")).toBeVisible();
  await expect(detail.getByRole("button", { name: "Desfazer baixa" })).toHaveCount(0);
  await expect(detail.getByRole("button", { name: "Estornar" })).toHaveCount(0);
  await expect(detail.getByRole("button", { name: "Pix devolvido" })).toHaveCount(0);
});

test("desfazer baixa: o admin desfaz no Connect e aqui, com o motivo e o código do autenticador", async ({ page }) => {
  test.setTimeout(90_000); // espera a próxima janela do autenticador
  await signIn(page, "desfazer-admin@e2e.invalid");
  const detail = await openPayments(page);
  await detail.getByRole("button", { name: "Desfazer baixa" }).click();

  const form = detail.getByRole("form", { name: "Desfazer a baixa" });
  await expect(form.getByText("Desfazer a baixa de R$ 37,90 de 10/06/2025")).toBeVisible();
  await expect(form.getByText("ID da transação: E2EDESFAZER0001")).toBeVisible();
  // nenhum motivo vem marcado: escolher errado muda o que vai ao Connect
  const wrongMatch = form.getByRole("radio", { name: /Baixa na pessoa ou nas entrevistas erradas/ });
  await expect(wrongMatch).not.toBeChecked();
  const submit = form.getByRole("button", { name: "Desfazer baixa" });
  // sem motivo, sem o que aconteceu e sem o código, não envia
  await expect(submit).toBeDisabled();
  await wrongMatch.click();

  // caso negado: a observação vai para o Connect, e dado pessoal nela é recusado antes de gastar o código
  await form.getByLabel("O que aconteceu *").fill("Pix foi para paula@exemplo.invalid");
  await form.getByLabel("Seu código do autenticador *").fill(await nextAuthenticatorCode());
  await submit.click();
  await expect(
    form.getByText("A observação vai para o Connect: tire dela CPF, CNPJ, e-mail, telefone e chave Pix")
  ).toBeVisible();

  await form.getByLabel("O que aconteceu *").fill("O Pix foi casado com a pessoa errada");
  await form.getByLabel("Seu código do autenticador *").fill(totp(TOTP_SECRET));
  await submit.click();
  await expect(page.getByText("Baixa desfeita no P+ Connect: as entrevistas voltaram a ficar a pagar")).toBeVisible();

  // a baixa original continua visível, agora com o estorno de hoje e a etiqueta do Connect
  await expect(detail.getByRole("tab", { name: "Baixas (2)" })).toBeVisible();
  await expect(detail.getByText("Baixa desfeita no Connect")).toBeVisible();
  await expect(detail.getByText("Estorno de R$ 37,90")).toBeVisible();
  await expect(detail.getByText("Desfeita no P+ Connect (Baixa na pessoa ou nas entrevistas erradas)", { exact: false })).toBeVisible();
  await expect(detail.getByRole("button", { name: "Desfazer baixa" })).toHaveCount(0);
});
