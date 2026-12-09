import { expect, test } from "@playwright/test";
import { signIn } from "./fixtures";

// Conferência do Connect (reunião com o financeiro de 03/12; decisões do Bruno de 04/12): a folha do P+ Connect
// espera a aprovação antes de virar conta. O lançamento do seed é o do projeto 1810, para 15/07/2030, com a
// pessoa 87 (Maria Exemplo) e a 91 (João Exemplo), que o Connect simulado conhece pelo nome.
// Os testes rodam na ordem (workers: 1): o caso negado vem antes da aprovação, com o lançamento ainda esperando,
// para o aviso escondido ser o da tela bloqueada e não o de uma lista vazia.

test("caso negado: com a tela bloqueada, nem o menu nem o aviso aparecem, e o endereço não abre", async ({ page }) => {
  await signIn(page, "conferencia-connect-bloqueada@e2e.invalid");
  const menu = page.getByRole("navigation", { name: "Menu principal" });
  await expect(menu.getByRole("link", { name: /^Contas a pagar/ })).toBeVisible();
  await expect(menu.getByRole("link", { name: "Conferência do Connect" })).toHaveCount(0);
  await expect(page.getByText(/esperando aprovação/)).toHaveCount(0);
  await page.goto("/conferencia-connect");
  await expect(page.getByRole("heading", { name: "Tela não liberada" })).toBeVisible();
});

test("o lançamento do Connect espera na conferência e, aprovado, vira a conta Do Connect com quem aprovou", async ({
  page,
}) => {
  // outra pessoa: o mesmo código do autenticador não vale duas vezes na mesma janela de 30 s
  await signIn(page, "conferencia-connect@e2e.invalid");

  // O Início avisa e leva à conferência
  const notice = page.getByRole("listitem").filter({ hasText: "1 lançamento do Connect esperando aprovação" });
  await expect(notice).toContainText("R$ 174,50");
  await notice.getByRole("link", { name: "Conferir" }).click();
  await expect(page.getByRole("heading", { name: "Financeiro - Conferência do Connect" })).toBeVisible();
  // o aviso do Início abre em todas as datas
  await expect(page).toHaveURL(/\/conferencia-connect\?modo=tudo$/);

  // A lista é por projeto (pedido de 09/12); um projeto sozinho já vem aberto, com um lançamento por data de pagamento
  const project = page
    .getByRole("row")
    .filter({ has: page.getByRole("button", { name: /lançamentos de 1810 Pesquisa da conferência E2E$/ }) });
  await expect(project).toContainText("1 novo");
  await expect(project).toContainText("R$ 174,50");
  const launches = page.getByRole("table", { name: "Lançamentos de 1810 Pesquisa da conferência E2E" });
  await expect(launches).toBeVisible();
  await project.getByRole("button", { name: "Esconder os lançamentos de 1810 Pesquisa da conferência E2E" }).click();
  await expect(launches).toBeHidden();
  await project.getByRole("button", { name: "Mostrar os lançamentos de 1810 Pesquisa da conferência E2E" }).click();
  const row = launches.getByRole("row").filter({ hasText: "15/07/2030" });
  // a descrição é a da conta em Contas a pagar
  await expect(row).toContainText("Entrevistadores do Connect · 1810 Pesquisa da conferência E2E");
  await expect(row).toContainText("Nova");
  await expect(row).toContainText("R$ 174,50");

  // Por dia: a data de pagamento junta os lançamentos de todos os projetos
  await page.getByRole("combobox", { name: "Agrupar por" }).click();
  await page.getByRole("option", { name: "Por dia" }).click();
  const day = page.getByRole("table", { name: "Lançamentos para 15/07/2030" });
  await expect(day.getByRole("row").filter({ hasText: "Entrevistadores do Connect · 1810" })).toContainText("R$ 174,50");
  await page.getByRole("combobox", { name: "Agrupar por" }).click();
  await page.getByRole("option", { name: "Por projeto" }).click();

  // O período, como nas outras telas: no dia de hoje não há lançamento, e a tela avisa o que espera em outras datas
  await page.getByRole("combobox", { name: "Visão por período" }).click();
  await page.getByRole("option", { name: "Dia", exact: true }).click();
  await expect(page.getByText("Nenhum lançamento esperando aprovação com esses filtros.")).toBeVisible();
  await expect(page.getByText("Mais 1 lançamento espera aprovação fora deste período.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Dia anterior" })).toBeVisible();
  await page.getByRole("button", { name: "Próximo dia" }).click();
  await expect(page.getByText("Mais 1 lançamento espera aprovação fora deste período.")).toBeVisible();
  await page.getByRole("button", { name: "Ver todas as datas" }).click();
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Conferir o lançamento de 1810 para 15/07/2030" }).click();

  // Como entra em Contas a pagar; as pessoas, a nota e com quem falar, lidos do Connect na hora
  const dialog = page.getByRole("dialog", { name: /Conferir lançamento/ });
  await expect(dialog.getByText("Entra em Contas a pagar como")).toBeVisible();
  await expect(dialog.getByText("Entrevistadores do Connect · 1810 Pesquisa da conferência E2E")).toBeVisible();
  await expect(dialog.getByText("Plano de contas:")).toBeVisible();
  await expect(dialog.getByRole("row", { name: /Maria Exemplo/ })).toContainText("R$ 110,20");
  await expect(dialog.getByRole("row", { name: /João Exemplo/ })).toContainText("R$ 64,30");
  await expect(dialog.getByText("Supervisora Exemplo")).toBeVisible();
  await expect(dialog.getByText("Responsável")).toBeVisible();
  await expect(dialog.getByText("Coordenadora Exemplo")).toBeVisible();

  // Aprovar pede confirmação; Voltar não aprova nada
  await dialog.getByRole("button", { name: "Aprovar lançamento" }).click();
  const confirm = page.getByRole("alertdialog", { name: "Aprovar o lançamento?" });
  await expect(confirm).toContainText("2 pessoas, 3 entrevistas, R$ 174,50");
  await confirm.getByRole("button", { name: "Voltar" }).click();
  await expect(confirm).toBeHidden();

  // O lançamento mudou no Connect enquanto a janela estava aberta: a recusa diz por quê e nada é aprovado
  const changed = "O lançamento mudou no P+ Connect desde que você abriu. Confira de novo antes de aprovar.";
  await page.route(
    "**/connect-review/*/*/approve",
    (route) => route.fulfill({ status: 409, json: { detail: changed } }),
    { times: 1 }
  );
  await dialog.getByRole("button", { name: "Aprovar lançamento" }).click();
  await confirm.getByRole("button", { name: "Aprovar lançamento" }).click();
  await expect(dialog.getByText(changed)).toBeVisible();
  await expect(dialog.getByRole("row", { name: /Maria Exemplo/ })).toBeVisible();

  // Conferido de novo, a aprovação passa
  await dialog.getByRole("button", { name: "Aprovar lançamento" }).click();
  await confirm.getByRole("button", { name: "Aprovar lançamento" }).click();
  await expect(page.getByText(/Lançamento aprovado: 2 pessoas, R\$\s174,50 em Contas a pagar\./)).toBeVisible();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("Nenhum lançamento esperando aprovação.")).toBeVisible();

  // A conta Do Connect, com o nome de quem aprovou no histórico
  await page.getByRole("button", { name: "Abrir a conta" }).click();
  await expect(page).toHaveURL(/\/contas-a-pagar\?modo=tudo&conta=\d+/);
  // a conta tem itens: o link abre a lista das pessoas, e o detalhe sai por "Ver detalhes"
  const payableRow = page.getByRole("row", { name: /Entrevistadores do Connect · 1810 Pesquisa da conferência E2E/ }).first();
  await expect(payableRow.getByRole("button", { name: "Esconder os itens" })).toBeVisible();
  await payableRow.getByRole("button", { name: "Ver detalhes" }).click();
  const account = page.getByRole("dialog");
  await expect(account).toContainText("Entrevistadores do Connect · 1810 Pesquisa da conferência E2E");
  await account.getByRole("tab", { name: "Histórico" }).click();
  await expect(account.getByText("Aprovada na Conferência do Connect: 2 entrevistadores, R$ 174,50")).toBeVisible();
  await expect(account.getByText(/conferencia-connect ·/)).toBeVisible();
});
