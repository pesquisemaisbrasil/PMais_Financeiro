import { expect, test, type BrowserContextOptions } from "@playwright/test";
import { TOTP_SECRET, signIn, submitPassword, totp } from "./fixtures";

/** O mesmo código do autenticador não vale duas vezes: espera a próxima janela de 30 s. */
async function nextAuthenticatorCode(): Promise<string> {
  const used = totp(TOTP_SECRET);
  while (totp(TOTP_SECRET) === used) await new Promise((resolve) => setTimeout(resolve, 1000));
  return totp(TOTP_SECRET);
}

// Recuperar a senha esquecida (06/12/2026, decisão do Bruno): o pedido no login avisa os administradores; em Acessos
// o admin gera uma senha provisória, mostrada uma vez, e a pessoa cria a dela no próximo login.
test("recuperar a senha: o pedido no login e a senha provisória gerada em Acessos", async ({
  page,
  browser,
  baseURL,
}, testInfo) => {
  test.setTimeout(120_000);
  // a resposta não diz se o e-mail existe: a mesma para um e-mail sem conta e para o de quem esqueceu
  for (const email of ["ninguem@e2e.invalid", "esqueceu@e2e.invalid"]) {
    await page.goto("/login");
    // o e-mail já digitado no login vem preenchido
    await page.getByLabel("E-mail").fill(email);
    await page.getByRole("button", { name: "Esqueci minha senha" }).click();
    await expect(page.getByRole("heading", { name: "Esqueci minha senha" })).toBeVisible();
    await expect(page.getByLabel("E-mail")).toHaveValue(email);
    await page.getByRole("button", { name: "Pedir senha nova" }).click();
    await expect(page.getByText(/Pedido enviado\. Se o e-mail estiver cadastrado/)).toBeVisible();
  }

  await signIn(page, "senha-admin@e2e.invalid");
  // o aviso chega ao admin, sem afirmar que foi a pessoa que pediu
  await page.getByRole("button", { name: /^Avisos/ }).click();
  await expect(page.getByText("Pedido de senha nova para esqueceu, feito na tela de login")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("navigation", { name: "Menu principal" }).getByRole("link", { name: "Acessos" }).click();
  await page.getByRole("tab", { name: "Pessoas e telas" }).click();
  await page.getByRole("row", { name: /esqueceu@e2e\.invalid/ }).getByRole("button", { name: "Senha de esqueceu" }).click();
  const dialog = page.getByRole("dialog", { name: "Senha de esqueceu" });

  // caso negado: código errado não gera nada
  await dialog.getByLabel("Seu código do autenticador *").fill("000000");
  await dialog.getByRole("button", { name: "Gerar senha provisória" }).click();
  await expect(dialog.getByText("Código de verificação inválido")).toBeVisible();

  await dialog.getByLabel("Seu código do autenticador *").fill(await nextAuthenticatorCode());
  await dialog.getByRole("button", { name: "Gerar senha provisória" }).click();
  const temporary = await dialog.getByLabel("Senha provisória").inputValue();
  expect(temporary).toHaveLength(12);
  await dialog.getByRole("button", { name: "Fechar", exact: true }).click();

  // a pessoa entra com a provisória, num navegador dela, e o sistema pede a senha nova
  const context = await browser.newContext({
    baseURL,
    locale: "pt-BR",
    timezoneId: "America/Sao_Paulo",
    storageState: testInfo.project.use.storageState as BrowserContextOptions["storageState"],
  });
  const own = await context.newPage();
  await submitPassword(own, "esqueceu@e2e.invalid", temporary);
  await expect(own.getByRole("heading", { name: "Crie a sua senha" })).toBeVisible();
  await context.close();
});
