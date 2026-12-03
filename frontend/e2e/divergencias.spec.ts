import { expect, test } from "@playwright/test";
import { signIn } from "./fixtures";

// A recusa do Connect não existe no seed (o Connect simulado aceita tudo): a lista vem pronta e o
// registro é conferido pelo que a tela envia. A regra no servidor está em tests/test_confirmation.py.
const REFUSED = {
  paymentRef: "fin-pay-000901",
  projectId: 1,
  projectTitle: "Projeto de teste",
  batchId: 1,
  receiptId: 1,
  page: 1,
  keyMasked: "fic***@exemplo.invalid",
  amount: "60.00",
  paidOn: "2030-05-02",
  code: "already_paid",
  message: "O Connect já tinha como pago o que este Pix paga (entrevistas ou adiantamento)",
  resolvedAt: null,
  resolvedBy: null,
  resolutionNote: null,
};

test("Divergências: marcar como resolvida com o que foi feito", async ({ page }) => {
  await signIn(page, "divergencias@e2e.invalid");
  let row: Record<string, unknown> = REFUSED;
  const sent: unknown[] = [];
  await page.route(
    (url) => url.pathname === "/finance/divergences",
    (route) => route.fulfill({ json: [row] })
  );
  await page.route(
    (url) => url.pathname === "/finance/divergences/fin-pay-000901/resolve",
    async (route) => {
      sent.push(route.request().postDataJSON());
      row = { ...REFUSED, resolvedAt: "2030-05-03T12:00:00Z", resolvedBy: "divergencias", resolutionNote: "Já estava paga lá" };
      await route.fulfill({ status: 204 });
    }
  );

  // no menu desde 30/11
  await page.getByRole("navigation", { name: "Menu principal" }).getByRole("link", { name: "Divergências" }).click();
  await expect(page.getByRole("tab", { name: "Abertas 1" })).toBeVisible();
  await page.getByRole("button", { name: "Marcar como resolvida a fin-pay-000901" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("o pagamento não muda");
  await dialog.getByRole("button", { name: "Marcar como resolvida" }).click();
  await expect(dialog.getByText("Diga o que foi feito.")).toBeVisible();
  await dialog.getByLabel("O que foi feito *").fill("Já estava paga lá");
  await dialog.getByRole("button", { name: "Marcar como resolvida" }).click();
  await expect(page.getByText("Divergência marcada como resolvida.")).toBeVisible();
  expect(sent).toEqual([{ note: "Já estava paga lá" }]);

  await expect(page.getByText("Nenhuma divergência aberta.")).toBeVisible();
  await page.getByRole("tab", { name: "Resolvidas 1" }).click();
  await expect(page.getByRole("row", { name: /fin-pay-000901/ })).toContainText("Já estava paga lá");
});
