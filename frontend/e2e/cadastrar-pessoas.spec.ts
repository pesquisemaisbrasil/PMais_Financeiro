import { expect, test, type BrowserContextOptions } from "@playwright/test";
import { TOTP_SECRET, signIn, submitPassword, totp } from "./fixtures";

/** O mesmo código do autenticador não vale duas vezes: espera a próxima janela de 30 s. */
async function nextAuthenticatorCode(): Promise<string> {
  const used = totp(TOTP_SECRET);
  while (totp(TOTP_SECRET) === used) await new Promise((resolve) => setTimeout(resolve, 1000));
  return totp(TOTP_SECRET);
}

// Cadastrar pessoas e definir o nível pela tela (07/12/2026, pedido do Bruno): só o super admin cadastra, o sistema gera
// uma senha provisória mostrada uma vez, e o nível (Usuário ou Admin) também muda pela tela. Remover (10/12): a conta fica
// desativada e a pessoa não entra mais.
test("o super admin cadastra uma pessoa, passa a senha provisória, muda o nível dela e a remove", async ({
  page,
  browser,
  baseURL,
}, testInfo) => {
  test.setTimeout(180_000);
  await signIn(page, "cadastro-super@e2e.invalid");
  await page.getByRole("navigation", { name: "Menu principal" }).getByRole("link", { name: "Acessos" }).click();
  await page.getByRole("tab", { name: "Pessoas e telas" }).click();
  await page.getByRole("button", { name: "Cadastrar pessoa" }).click();
  const dialog = page.getByRole("dialog", { name: "Cadastrar pessoa" });

  // caso negado: o e-mail de quem já tem conta, em maiúsculas
  await dialog.getByLabel("Nome *").fill("Pessoa Nova");
  await dialog.getByLabel("E-mail *").fill("ANA@e2e.invalid");
  await dialog.getByLabel("Seu código do autenticador *").fill(await nextAuthenticatorCode());
  await dialog.getByRole("button", { name: "Cadastrar" }).click();
  await expect(dialog.getByText("Já existe uma pessoa com este e-mail")).toBeVisible();
  // o campo volta vazio, mas a recusa veio antes do código: o mesmo código ainda vale
  await expect(dialog.getByLabel("Seu código do autenticador *")).toHaveValue("");

  await dialog.getByLabel("E-mail *").fill("pessoa-nova@e2e.invalid");
  await dialog.getByRole("radio", { name: /^Usuário/ }).check();
  await dialog.getByLabel("Seu código do autenticador *").fill(totp(TOTP_SECRET));
  await dialog.getByRole("button", { name: "Cadastrar" }).click();
  const temporary = await dialog.getByLabel("Senha provisória").inputValue();
  expect(temporary).toHaveLength(12);
  // a senha só aparece agora: o Esc não fecha a janela, só o botão Fechar
  await page.keyboard.press("Escape");
  await expect(dialog.getByLabel("Senha provisória")).toBeVisible();
  await dialog.getByRole("button", { name: "Fechar", exact: true }).click();

  const row = page.getByRole("row", { name: /pessoa-nova@e2e\.invalid/ });
  await expect(row.getByText("Usuário", { exact: true })).toBeVisible();

  // o nível muda pela tela: Usuário vira Admin
  await row.getByRole("button", { name: "Nível de Pessoa Nova" }).click();
  const level = page.getByRole("dialog", { name: "Nível de Pessoa Nova" });
  await expect(level.getByText(/Hoje: Usuário./)).toBeVisible();
  await level.getByRole("radio", { name: /^Admin/ }).check();
  await level.getByLabel("Seu código do autenticador *").fill(await nextAuthenticatorCode());
  await level.getByRole("button", { name: "Mudar para Admin" }).click();
  await expect(level).toBeHidden();
  await expect(row.getByText("Admin", { exact: true })).toBeVisible();

  // a pessoa entra com a provisória, num navegador dela, e o sistema pede a senha nova
  const context = await browser.newContext({
    baseURL,
    locale: "pt-BR",
    timezoneId: "America/Sao_Paulo",
    storageState: testInfo.project.use.storageState as BrowserContextOptions["storageState"],
  });
  const own = await context.newPage();
  await submitPassword(own, "pessoa-nova@e2e.invalid", temporary);
  await expect(own.getByRole("heading", { name: "Crie a sua senha" })).toBeVisible();

  // removida, sai da lista e a senha não entra mais
  await row.getByRole("button", { name: "Remover Pessoa Nova" }).click();
  const removal = page.getByRole("dialog", { name: "Remover Pessoa Nova?" });
  await expect(removal.getByText(/perde o acesso no próximo clique/)).toBeVisible();
  await removal.getByLabel("Seu código do autenticador *").fill(await nextAuthenticatorCode());
  await removal.getByRole("button", { name: "Remover", exact: true }).click();
  await expect(removal).toBeHidden();
  await expect(row).toHaveCount(0);
  await submitPassword(own, "pessoa-nova@e2e.invalid", temporary);
  await expect(own.getByText("E-mail ou senha incorretos")).toBeVisible();
  await context.close();
});

test("o admin vê as pessoas, mas não cadastra nem muda o nível", async ({ page }) => {
  await signIn(page, "cadastro-admin@e2e.invalid");
  await page.getByRole("navigation", { name: "Menu principal" }).getByRole("link", { name: "Acessos" }).click();
  await page.getByRole("tab", { name: "Pessoas e telas" }).click();
  await expect(page.getByRole("row", { name: /ana@e2e\.invalid/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Cadastrar pessoa" })).toHaveCount(0);
  await expect(page.getByText("Só o super admin cadastra, remove e muda o nível das pessoas.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Nível de / })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Remover / })).toHaveCount(0);
});
