import { expect, test } from "@playwright/test";
import { signIn } from "./fixtures";
import { ofx, type OfxLine } from "./ofx";

const NAME = "MARIA EXEMPLO DA SILVA"; // fictício: o nome de quem pagou, que vai na descrição do Pix

const FIRST = ofx(
  ["20300305", "-200.00", "X1", `PIX ENVIADO ${NAME}`],
  ["20300306", "1500.50", "X2", "PIX RECEBIDO Conciliação"],
  ["20300307", "-18.90", "X3", "TARIFA DO MÊS"]
);
const OVERLAP = ofx(
  ["20300307", "-18.90", "X3", "TARIFA DO MÊS"], // já estava
  ["20300308", "300.00", "X4", "PIX RECEBIDO Outro cliente"]
);

test("conta bancária com os dados do banco e extrato importado sem duplicar", async ({ page }) => {
  await signIn(page, "extrato@e2e.invalid");

  // ---- Cadastros → Contas bancárias: banco, agência, conta, tipo e saldo inicial ----
  await page.goto("/cadastros?aba=bankAccounts");
  await page.getByRole("button", { name: "Nova conta bancária" }).click();
  const form = page.getByRole("dialog");
  await expect(form.getByLabel("Banco", { exact: true })).toHaveValue("Itaú"); // o banco de hoje já vem preenchido
  await form.getByRole("combobox", { name: "Empresa *" }).click();
  await page.getByRole("option", { name: "PPlus" }).click();
  await form.getByLabel("Nome *").fill("Itaú · Extrato E2E");
  await form.getByLabel("Código no sistema antigo").fill("31");
  await form.getByLabel("Agência").fill("12 34 abc");
  await form.getByLabel("Conta").fill("98765-4");
  await form.getByLabel("Saldo inicial").fill("1.000,00");
  // saldo sem data é recusado, e agência com letras também
  await form.getByRole("button", { name: "Cadastrar" }).click();
  await expect(form.getByText("A agência tem só números, hífen e o dígito (pode ser X)")).toBeVisible();
  await form.getByLabel("Agência").fill("1234");
  await form.getByRole("button", { name: "Cadastrar" }).click();
  await expect(form.getByText("Informe a data do saldo inicial")).toBeVisible();
  await form.getByLabel("Data do saldo").fill("2030-03-01");
  await form.getByRole("button", { name: "Cadastrar" }).click();
  const account = page.getByRole("row", { name: /Itaú · Extrato E2E/ });
  // a lista é como a do sistema antigo (24/11): Empresa | Código | Nome | Tipo | Banco | Agência | Conta
  await expect(page.getByRole("columnheader")).toHaveText([
    "Empresa",
    "Código",
    "Nome",
    "Tipo",
    "Banco",
    "Agência",
    "Conta",
    "Infos",
    "Ações",
  ]);
  await expect(account).toContainText("CC");
  await expect(account).toContainText("98765-4");

  // ---- Conferência bancária: importar o extrato (no menu de novo desde 30/11) ----
  await page.goto("/conferencia-bancaria");
  await expect(page.getByRole("heading", { name: "Conferência bancária" })).toBeVisible();
  await page.getByRole("combobox", { name: "Conta bancária" }).click();
  // a conta aparece com o código e o nome (02/12: "Banco Itau" e "Banco Itaú" confundiam)
  await page.getByRole("option", { name: "31 · Itaú · Extrato E2E", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Conta bancária" })).toHaveText("31 · Itaú · Extrato E2E");
  await expect(page.getByText("Itaú · ag. 1234 · conta 98765-4 · CC")).toBeVisible();
  await expect(page.getByText("Nenhum extrato importado nesta conta ainda.")).toBeVisible();

  // Arquivo que não é extrato: a mensagem do servidor, e nada é gravado
  await page.getByRole("button", { name: "Importar extrato" }).click();
  const importer = page.getByRole("dialog");
  await importer.getByLabel("Extrato do banco").setInputFiles({
    name: "nao-e-extrato.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("isto não é um extrato", "utf-8"),
  });
  await expect(importer.getByText("Não foi possível ler o extrato — envie OFX ou CSV do banco")).toBeVisible();
  await expect(importer.getByRole("button", { name: "Importar" })).toBeDisabled();
  // Tipo de arquivo errado: a tela recusa antes de enviar
  await importer.getByLabel("Extrato do banco").setInputFiles({
    name: "extrato.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4\n"),
  });
  await expect(importer.getByText("extrato.pdf: envie o extrato em OFX ou CSV")).toBeVisible();

  // OFX de verdade: a prévia mostra o que entra antes de gravar
  await importer.getByLabel("Extrato do banco").setInputFiles({ name: "extrato-marco.ofx", mimeType: "application/x-ofx", buffer: FIRST });
  const tile = (label: string) => importer.getByText(label, { exact: true }).locator("xpath=..");
  await expect(tile("Linhas novas")).toContainText("3");
  await expect(tile("Já estavam")).toContainText("0");
  await expect(tile("Período")).toContainText("05/03/2030 a 07/03/2030");
  await expect(tile("Entradas novas")).toContainText("R$ 1.500,50");
  await expect(tile("Saídas novas")).toContainText("R$ 218,90");
  await expect(importer.getByText(`PIX ENVIADO ${NAME}`)).toBeVisible();
  await importer.getByRole("button", { name: "Importar 3 linhas novas" }).click();
  await expect(page.getByText("3 linhas importadas.")).toBeVisible();

  // As linhas aparecem, da mais nova para a mais antiga, e a descrição volta legível
  await expect(page.getByRole("row", { name: /07\/03\/2030 TARIFA DO MÊS/ })).toBeVisible();
  await expect(page.getByRole("row", { name: new RegExp(`05/03/2030 PIX ENVIADO ${NAME}`) })).toContainText("-R$ 200,00");
  const lines = await page.getByRole("row", { name: /^\d{2}\/03\/2030 / }).allTextContents();
  expect(lines.map((line) => line.slice(0, 10))).toEqual(["07/03/2030", "06/03/2030", "05/03/2030"]);
  await expect(page.getByText("3 linhas · página 1 de 1")).toBeVisible();
  const history = page.getByRole("region", { name: "Extratos importados" });
  await expect(history.getByRole("row", { name: /extrato-marco\.ofx/ })).toContainText("05/03/2030 a 07/03/2030");

  // O mesmo arquivo de novo: a prévia avisa e não deixa importar; nada duplica
  await page.getByRole("button", { name: "Importar extrato" }).click();
  await importer.getByLabel("Extrato do banco").setInputFiles({ name: "extrato-marco.ofx", mimeType: "application/x-ofx", buffer: FIRST });
  await expect(importer.getByText(/Este mesmo arquivo já foi importado em/)).toBeVisible();
  await expect(importer.getByRole("button", { name: "Nada novo para importar" })).toBeDisabled();
  await importer.getByRole("button", { name: "Cancelar" }).click();

  // Outro extrato que se sobrepõe: só a linha nova entra
  await page.getByRole("button", { name: "Importar extrato" }).click();
  await importer.getByLabel("Extrato do banco").setInputFiles({ name: "extrato-sobreposto.ofx", mimeType: "application/x-ofx", buffer: OVERLAP });
  await importer.getByRole("button", { name: "Importar 1 linha nova" }).click();
  await expect(page.getByText("1 linha importada, 1 já estava.")).toBeVisible();
  await expect(page.getByText("4 linhas · página 1 de 1")).toBeVisible();
  await expect(history.getByRole("row", { name: /extrato-sobreposto\.ofx/ })).toBeVisible();

  // Extrato que parece ser de outra conta: o aviso fica e só importa depois de a pessoa confirmar,
  // porque a linha importada não se apaga
  await page.getByRole("button", { name: "Importar extrato" }).click();
  await importer.getByLabel("Extrato do banco").setInputFiles({
    name: "extrato-outra-conta.ofx",
    mimeType: "application/x-ofx",
    buffer: Buffer.from(
      ofx(["20300309", "-50.00", "X9", "PIX ENVIADO Outra conta"]).toString("latin1").replace("98765-4", "11111-1"),
      "latin1"
    ),
  });
  await expect(importer.getByText("O arquivo parece ser de outra conta bancária")).toBeVisible();
  const importOther = importer.getByRole("button", { name: "Importar 1 linha nova" });
  await expect(importOther).toBeDisabled();
  await importer.getByLabel(/Conferi: este extrato é mesmo da conta/).check();
  await expect(importOther).toBeEnabled();
  await importOther.click(); // o servidor só aceita com a confirmação
  await expect(page.getByText("1 linha importada.")).toBeVisible();

  // O período como em Contas a pagar (02/12): abre em Tudo, e Dia parte do último dia do extrato
  // importado (09/03/2030), não de hoje; as setas andam um dia, e o filtro vale para as linhas e os totais
  const view = page.getByRole("combobox", { name: "Visão por período" });
  await expect(view).toContainText("Tudo");
  await expect(page.getByRole("button", { name: "Escolher datas: Todo o período" })).toBeVisible();
  await view.click();
  await expect(page.getByRole("option")).toHaveText(["Dia", "Semana", "Mês", "Ano", "Tudo", "Período"]);
  await page.getByRole("option", { name: "Dia", exact: true }).click();
  await expect(page.getByRole("button", { name: "Escolher datas: 09/03/2030 até 09/03/2030" })).toBeVisible();
  for (let back = 0; back < 3; back++) await page.getByRole("button", { name: "Dia anterior" }).click();
  await expect(page.getByRole("button", { name: "Escolher datas: 06/03/2030 até 06/03/2030" })).toBeVisible();
  await expect(page.getByText("1 linha · página 1 de 1")).toBeVisible();
  await expect(page.getByRole("row", { name: /PIX RECEBIDO Conciliação/ })).toBeVisible();
  // a semana vai de segunda a domingo: 04/03 a 10/03/2030
  await view.click();
  await page.getByRole("option", { name: "Semana", exact: true }).click();
  await expect(page.getByRole("button", { name: "Escolher datas: 04/03/2030 até 10/03/2030" })).toBeVisible();
  await expect(page.getByText("5 linhas · página 1 de 1")).toBeVisible();
  await page.getByRole("button", { name: "Próxima semana" }).click();
  await expect(page.getByText("Nenhuma linha do extrato nesse período.")).toBeVisible();
  await view.click();
  await page.getByRole("option", { name: "Tudo", exact: true }).click();
  await expect(page.getByText("5 linhas · página 1 de 1")).toBeVisible();

  // As colunas ordenam (02/12): a lista é paginada, então quem ordena é o servidor
  const statement = page.locator('[data-tour="extrato"]');
  const firstRow = statement.getByRole("row").nth(1);
  await expect(statement.getByRole("columnheader", { name: "Data" })).toHaveAttribute("aria-sort", "descending");
  await statement.getByRole("button", { name: "Valor", exact: true }).click();
  await expect(statement.getByRole("columnheader", { name: "Valor" })).toHaveAttribute("aria-sort", "ascending");
  await expect(firstRow).toContainText("-R$ 200,00");
  await statement.getByRole("button", { name: "Valor", exact: true }).click();
  await expect(firstRow).toContainText("R$ 1.500,50");
  await statement.getByRole("button", { name: "Descrição", exact: true }).click();
  await expect(firstRow).toContainText(`PIX ENVIADO ${NAME}`);
  await statement.getByRole("button", { name: "Data", exact: true }).click();
  await expect(firstRow).toContainText(`PIX ENVIADO ${NAME}`); // 05/03, a mais antiga

  // Conta com extrato não se exclui: só se inativa
  await page.goto("/cadastros?aba=bankAccounts");
  await page.getByRole("row", { name: /Itaú · Extrato E2E/ }).getByRole("button", { name: /^Excluir / }).click();
  await expect(page.getByText(/tem lançamentos ou extratos: inative em vez de excluir/)).toBeVisible();

  // Inativa a conta: ela sai das listas de escolha. É também o que mantém os outros testes iguais,
  // porque "Dar baixa" só escolhe a conta sozinho quando a empresa tem uma só conta ativa.
  await page.getByRole("button", { name: "Inativar Itaú · Extrato E2E" }).click();
  await expect(page.getByRole("button", { name: "Reativar Itaú · Extrato E2E" })).toBeVisible();
  await page.goto("/conferencia-bancaria");
  await page.getByRole("combobox", { name: "Conta bancária" }).click();
  await expect(page.getByRole("option", { name: "Itaú · Extrato E2E" })).toHaveCount(0);
});

test("conciliar a última linha da última página volta para a página que existe", async ({ page }) => {
  await signIn(page, "paginacao@e2e.invalid");
  await page.goto("/conferencia-bancaria");
  await page.getByRole("combobox", { name: "Conta bancária" }).click();
  await page.getByRole("option", { name: "Bradesco · MC" }).click();

  // 51 saídas, cada uma num dia: 50 na primeira página e a mais antiga sozinha na segunda
  const lines = Array.from({ length: 51 }, (_, index): OfxLine => {
    const day = String((index % 28) + 1).padStart(2, "0");
    const month = index < 28 ? "05" : "06";
    return [`2031${month}${day}`, "-10.00", `PG${index}`, `PIX ENVIADO LINHA ${String(index).padStart(2, "0")}`];
  });
  await page.getByRole("button", { name: "Importar extrato" }).click();
  const importer = page.getByRole("dialog");
  await importer.getByLabel("Extrato do banco").setInputFiles({
    name: "extrato-longo.ofx",
    mimeType: "application/x-ofx",
    buffer: ofx(...lines),
  });
  await importer.getByRole("button", { name: "Importar 51 linhas novas" }).click();
  await expect(page.getByText("51 linhas importadas.")).toBeVisible();

  await page.getByRole("tab", { name: "Pendentes 51" }).click();
  await page.getByRole("button", { name: "Próxima" }).click();
  await expect(page.getByText("51 linhas · página 2 de 2")).toBeVisible();

  // Marcar a única linha da página 2 como exceção: a lista fica com 50 e volta para a página 1
  await page.getByRole("button", { name: "PIX ENVIADO LINHA 00", exact: true }).click();
  const panel = page.getByRole("complementary", { name: "Linha escolhida" });
  await panel.getByRole("button", { name: "Marcar exceção" }).click();
  await panel.getByLabel("Motivo *").fill("Teste de paginação");
  await panel.getByRole("combobox", { name: "Classificação" }).click();
  await page.getByRole("option", { name: "Tarifa", exact: true }).click();
  await panel.getByRole("button", { name: "Confirmar exceção" }).click();
  await expect(page.getByText("Linha marcada como exceção.")).toBeVisible();

  await expect(page.getByRole("tab", { name: "Pendentes 50" })).toBeVisible();
  await expect(page.getByText("50 linhas · página 1 de 1")).toBeVisible();
  await expect(page.getByText("Nenhuma linha nessa situação.")).toHaveCount(0);
});

test("se as contas bancárias não carregam, a tela diz o erro, não diz que não há conta, e tenta de novo", async ({
  page,
}) => {
  await signIn(page, "contas-erro@e2e.invalid");
  await page.route("**/records/bankAccounts", (route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Falha de teste" }) })
  );
  await page.goto("/conferencia-bancaria");

  await expect(page.getByText("Falha de teste")).toBeVisible();
  await expect(page.getByText("Nenhuma conta bancária ativa.")).toHaveCount(0);

  await page.unroute("**/records/bankAccounts");
  await page.getByRole("button", { name: "Tentar de novo" }).click();
  await expect(page.getByRole("combobox", { name: "Conta bancária" })).toBeVisible();
  await expect(page.getByText("Falha de teste")).toHaveCount(0);
});

test("mudar o período rápido: a resposta atrasada do filtro anterior não troca a lista", async ({ page }) => {
  // Defeito visto no CI em 25/11: duas buscas seguidas (era o "De" e o "Até"; desde 02/12, trocar de
  // Mês para Dia), e a primeira, se chegasse por último, voltava a lista para as linhas de um período
  // que já tinha mudado. Aqui o servidor é simulado e a resposta do mês chega depois de propósito.
  await signIn(page, "extrato-ordem@e2e.invalid");
  const line = (id: number, day: string) => ({
    id,
    postedOn: `2030-03-${day}`,
    description: `LINHA DO DIA ${day}`,
    amount: "10.00",
    statementId: 1,
    reconciliation: null,
  });
  const list = (items: ReturnType<typeof line>[]) => ({
    items,
    total: items.length,
    page: 1,
    pageSize: 50,
    counts: { pending: items.length, reconciled: 0, exceptions: 0 },
    income: (items.length * 10).toFixed(2),
    expense: "0.00",
  });
  // o mês tem datas diferentes no "from" e no "to"; o dia, a mesma
  const wholeMonth = (url: URL) =>
    url.searchParams.has("from") && url.searchParams.get("from") !== url.searchParams.get("to");
  await page.route("**/bank-accounts/*/transactions?*", async (route) => {
    const url = new URL(route.request().url());
    if (wholeMonth(url)) {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      return route.fulfill({ json: list([line(2, "06"), line(3, "07")]) });
    }
    if (url.searchParams.has("to")) return route.fulfill({ json: list([line(2, "06")]) });
    return route.fulfill({ json: list([line(1, "05"), line(2, "06"), line(3, "07")]) });
  });

  await page.goto("/conferencia-bancaria");
  await expect(page.getByText("3 linhas · página 1 de 1")).toBeVisible();
  const late = page.waitForResponse((response) => wholeMonth(new URL(response.url())));
  const view = page.getByRole("combobox", { name: "Visão por período" });
  await view.click();
  await page.getByRole("option", { name: "Mês", exact: true }).click();
  await view.click();
  await page.getByRole("option", { name: "Dia", exact: true }).click();
  await expect(page.getByText("1 linha · página 1 de 1")).toBeVisible();

  // a resposta atrasada chega, e a lista continua a do período de agora
  await late;
  await page.waitForTimeout(500); // o tempo de a tela trocar a lista, se fosse trocar
  await expect(page.getByText("1 linha · página 1 de 1")).toBeVisible();
  await expect(page.getByRole("row", { name: /LINHA DO DIA 07/ })).toHaveCount(0);
});
