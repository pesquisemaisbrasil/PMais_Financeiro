import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import { addDays } from "../src/lib/payables";
import { box, signIn } from "./fixtures";

async function choose(page: Page, label: string, option: string | RegExp) {
  await page.getByRole("dialog").getByRole("combobox", { name: label }).click();
  await page.getByRole("option", { name: option }).click();
}

test("a conta marcada logo depois de Limpar filtros continua marcada", async ({ page }) => {
  // Defeito visto no CI em 25/11: o "Limpar filtros" já aplica a busca vazia, mas a espera de
  // 300 ms da caixa de busca disparava de novo e apagava a seleção feita nesse meio-tempo.
  await signIn(page, "selecao@e2e.invalid");
  await page.goto("/contas-a-pagar");
  await page.getByRole("combobox", { name: "Visão por período" }).click();
  await page.getByRole("option", { name: "Tudo" }).click();
  await page.getByLabel("Buscar conta, fornecedor, NF, projeto ou valor").fill("telefonia");
  await expect(page.getByRole("button", { name: /^Total/ })).toContainText("1 conta");

  await page.getByRole("button", { name: /Limpar filtros/ }).click();
  await page.getByRole("checkbox", { name: "Selecionar Telefonia e internet" }).check();
  await expect(page.getByText("1 selecionada")).toBeVisible();
  await page.waitForTimeout(600); // passa da espera da busca, que antes apagava a seleção
  await expect(page.getByText("1 selecionada")).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Selecionar Telefonia e internet" })).toBeChecked();
});

test("do Início ao Contas a pagar: abrir itens, dar baixa e lançar conta", async ({ page }) => {
  const blocked: string[] = [];
  page.on("console", (message) => {
    if (/Content Security Policy/i.test(message.text())) blocked.push(message.text());
  });

  await signIn(page, "contas@e2e.invalid");

  // Início: resumo com o que vem do banco, inclusive o a receber e o saldo nos bancos
  await expect(page.getByText("R$ 389,90").first()).toBeVisible();
  await expect(page.getByText("Vence hoje: Passagens de ônibus · campo")).toBeVisible();
  await expect(page.getByRole("group", { name: "A receber em aberto" })).toBeVisible();
  await expect(page.getByRole("group", { name: "Saldo nos bancos" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Próximos vencimentos" })).toBeVisible();
  const badge = page.getByRole("link", { name: /Contas a pagar/ }).getByTitle(/pendências/);
  await expect(badge).toHaveText("6");

  await page.getByRole("link", { name: /Contas a pagar/ }).click();
  await expect(page.getByRole("heading", { name: "Contas a pagar" })).toBeVisible();

  // Abre nas contas do dia
  const total = page.getByRole("button", { name: /^Total/ });
  await expect(total).toContainText("R$ 6.310,00");
  await expect(total).toContainText("5 contas");
  // O grupo de lançamentos fica dentro de Filtros, com a contagem de cada um
  await page.getByRole("button", { name: /^Filtros/ }).click();
  await page.getByRole("combobox", { name: "Grupo de lançamentos" }).click();
  await expect(page.getByRole("option", { name: /Do Connect/ })).toContainText("(1)");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Ver \d+ contas?$/ }).click();

  // Lançamento agrupado abre as pessoas na própria linha
  await page.getByRole("row", { name: /4 entrevistadores/ }).getByRole("button", { name: "Mostrar os itens" }).click();
  await expect(page.getByText("Sandra Ribeiro (exemplo)")).toBeVisible();
  await page.getByRole("button", { name: "Esconder os itens" }).click();
  const incentives = page.getByRole("row", { name: /14 entrevistados/ });
  await incentives.getByRole("button", { name: "Mostrar os itens" }).click();
  await expect(page.getByText("14 pessoas · R$ 2.800,00")).toBeVisible();
  await page.getByLabel("Buscar pessoa").fill("Entrevistado 03");
  await expect(page.getByText("Entrevistado 03", { exact: true })).toBeVisible();
  await expect(page.getByText("Entrevistado 04", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Esconder os itens" }).click();

  // Provisão e Connect não têm baixa direta
  await expect(
    page.getByRole("row", { name: /Gráfica · PRJ-1804/ }).getByRole("button", { name: "Dar baixa" })
  ).toHaveCount(0);
  await expect(
    page.getByRole("row", { name: /4 entrevistadores/ }).getByRole("button", { name: "Dar baixa" })
  ).toHaveCount(0);

  // Baixa
  await page.getByRole("row", { name: /Passagens de ônibus/ }).getByRole("button", { name: "Dar baixa" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Confirmar baixa" }).click();
  await expect(page.getByText("Conta paga: Passagens de ônibus · campo.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Pagos/ })).toContainText("R$ 320,00");
  await expect(badge).toHaveText("5");

  // Histórico guarda a baixa, e o estorno devolve o valor
  await page.getByRole("row", { name: /Passagens de ônibus/ }).getByRole("button", { name: "Ver detalhes" }).click();
  await page.getByRole("tab", { name: /Baixas/ }).click();
  // quem lançou a baixa e quando (03/12)
  await expect(page.getByText(/^Lançada por contas em \d{2}\/\d{2}\/\d{4} \d{2}:\d{2}:\d{2}$/)).toBeVisible();
  await page.getByRole("button", { name: "Estornar" }).click();
  await page.getByLabel("Motivo").fill("Conta errada");
  await page.getByRole("dialog").getByRole("button", { name: "Estornar" }).last().click();
  await expect(page.getByText(/Feito\. Pendente agora: R\$\s320,00\./)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: /^Pagos/ })).toContainText("R$ 0,00");

  // Lançar conta nova, que já aparece no dia
  await page.getByRole("button", { name: "Nova conta a pagar" }).click();
  const form = page.getByRole("dialog");
  // Na ordem da tela antiga (18/11): os valores alinhados com os outros campos e antes da forma de
  // pagamento; o rateio (com o "Colar várias linhas") logo abaixo do projeto; a descrição numa caixa de
  // várias linhas; e só então "Repetir esta conta"
  const payment = await box(form.getByRole("combobox", { name: "Forma de pagamento *" }));
  const grossField = await box(form.getByLabel("Valor principal (R$) *"));
  const netField = await box(form.getByLabel("Valor líquido"));
  const projectField = await box(form.getByRole("combobox", { name: "Projeto *" }));
  const unitField = await box(form.getByRole("combobox", { name: "Unidade *" }));
  const paste = await box(form.getByText("Colar várias linhas da planilha"));
  const repeat = await box(form.getByLabel("Repetir esta conta"));
  const description = await box(form.getByLabel("Descrição *"));
  expect(payment.y).toBeGreaterThan(netField.y + netField.height);
  expect(Math.abs(grossField.x - payment.x)).toBeLessThan(2);
  expect(paste.y).toBeGreaterThan(projectField.y + projectField.height);
  expect(paste.y).toBeLessThan(unitField.y);
  expect(description.height).toBeGreaterThan(80);
  expect(repeat.y).toBeGreaterThan(description.y + description.height);
  // Palavra comprida, sem espaço, quebra dentro da caixa e não empurra a janela para o lado
  await form.getByLabel("Descrição *").fill("a".repeat(255));
  expect(await form.evaluate((dialog) => dialog.scrollWidth <= dialog.clientWidth)).toBe(true);
  expect(repeat.y).toBeGreaterThan(paste.y + paste.height);
  await form.getByRole("button", { name: "Lançar conta" }).click();
  await expect(form.getByText("Informe um valor maior que zero.")).toBeVisible();
  // O campo mostra dd/mm/aaaa (18/11); as contas do teste usam aaaa-mm-dd
  const [todayDay, todayMonth, todayYear] = (await form.getByLabel("Programação *").inputValue()).split("/");
  const today = `${todayYear}-${todayMonth}-${todayDay}`;
  await form.getByLabel("Vencimento *").fill(today);
  await form.getByLabel("Valor principal (R$) *").fill("1.000,50");
  await choose(page, "Fornecedor *", /Exata/);
  await choose(page, "Plano de contas *", /Serviços de terceiros/);
  await form.getByLabel("Descrição *").fill("Consultoria de teste");
  await choose(page, "Unidade *", /Consumo SP · PPlus/); // a empresa vem da unidade
  await choose(page, "Centro de custo *", "Administrativo");
  // Forma de pagamento e Projeto têm busca, mesmo com poucas opções
  await form.getByRole("combobox", { name: "Forma de pagamento *" }).click();
  await page.getByLabel("Buscar na lista").fill("pi");
  await expect(page.getByRole("option", { name: "Boleto" })).toHaveCount(0);
  await page.getByRole("option", { name: "Pix" }).click();
  await form.getByRole("combobox", { name: "Projeto *", exact: true }).click();
  await page.getByLabel("Buscar na lista").fill("1790");
  await expect(page.getByRole("option", { name: /PRJ-1790/ })).toBeVisible();
  await expect(page.getByRole("option", { name: /PRJ-1804/ })).toHaveCount(0);
  await page.keyboard.press("Escape");
  // Dividir entre projetos nos campos, sem digitar separador: a tela diz quanto falta
  await form.getByRole("button", { name: "Adicionar projeto" }).click();
  await form.getByRole("combobox", { name: "Projeto da linha 1" }).click();
  await page.getByRole("option", { name: /PRJ-1804/ }).click();
  await form.getByLabel("Valor da linha 1 (R$)").fill("1.000,00");
  await expect(form.getByText(/Faltam R\$\s0,50 para fechar\./)).toBeVisible();
  await form.getByRole("button", { name: "Lançar conta" }).click();
  await expect(form.getByText(/somam R\$\s1\.000,00.*R\$\s1\.000,50/)).toBeVisible();
  // Colar da planilha com espaço (ou tabulação) vira os campos, para conferir antes de lançar
  await form.getByText("Colar várias linhas da planilha").click();
  await form.getByLabel("Linhas coladas da planilha").fill("1804 500,50\n1790 500,00");
  await form.getByRole("button", { name: "Passar para os campos" }).click();
  await expect(form.getByLabel("Valor da linha 2 (R$)")).toHaveValue("500,00");
  await expect(form.getByText(/A divisão fecha com o valor da conta/)).toBeVisible();
  await form.getByRole("button", { name: "Lançar conta" }).click();
  await expect(page.getByRole("row", { name: /Consultoria de teste/ })).toContainText("PRJ-1804, PRJ-1790");
  await expect(total).toContainText("6 contas");

  // Busca e filtro combinados
  await page.getByLabel("Buscar conta, fornecedor, NF, projeto ou valor").fill("consultoria");
  await expect(total).toContainText("1 conta");
  await page.getByRole("button", { name: /Limpar filtros/ }).click();
  await expect(total).toContainText("6 contas");

  // O período troca sem sair da tela
  await page.getByRole("combobox", { name: "Visão por período" }).click();
  await page.getByRole("option", { name: "Tudo" }).click();
  await expect(page.getByRole("button", { name: /^Vencidos/ })).toContainText("R$ 389,90");

  // Trocar de página limpa a seleção: o lote só age no que está à vista
  await page.getByRole("checkbox", { name: "Selecionar Telefonia e internet" }).check();
  await expect(page.getByText("1 selecionada")).toBeVisible();
  await page.getByRole("button", { name: "Próxima página" }).click();
  await expect(page.getByText("1 selecionada")).toHaveCount(0);
  await page.getByRole("button", { name: "Página anterior" }).click();

  // Baixa em lote: cada conta leva o seu comprovante, e sem todos eles não baixa (Bruno, 27/11/2026)
  await page.getByRole("checkbox", { name: "Selecionar Honorários contábeis" }).check();
  await page.getByRole("checkbox", { name: "Selecionar Licenças de software" }).check();
  await page.getByRole("button", { name: "Dar baixa" }).first().click();
  const batch = page.getByRole("dialog");
  await expect(batch).toContainText("2 contas");
  await choose(page, "Forma", "Pix");
  const payBoth = batch.getByRole("button", { name: "Baixar 2 contas" });
  await expect(payBoth).toBeDisabled();
  const receipt = (name: string) => ({
    name,
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4\n%comprovante fictício do teste\n"),
  });
  await batch
    .getByLabel("Comprovante de Contabilidade Exata")
    .setInputFiles({ name: "comprovante.txt", mimeType: "text/plain", buffer: Buffer.from("texto") });
  await expect(batch.getByText("comprovante.txt: envie PDF, imagem, planilha, documento ou XML de até 20 MB")).toBeVisible();
  await batch.getByLabel("Comprovante de Contabilidade Exata").setInputFiles(receipt("pix-contabilidade.pdf"));
  await expect(payBoth).toBeDisabled();
  await batch.getByLabel("Comprovante de Software Nuvem Ltda").setInputFiles(receipt("pix-software.pdf"));
  await expect(batch).toContainText("pix-software.pdf");
  await payBoth.click();
  await expect(page.getByText(/Baixa feita em 2 contas: .*, com os comprovantes\./)).toBeVisible();
  // o clipe das duas acende: o comprovante foi para a conta certa
  for (const description of ["Honorários contábeis", "Licenças de software"]) {
    await expect(
      page.getByRole("row", { name: new RegExp(description) }).getByRole("button", { name: /^Ver documentos/ })
    ).toBeVisible();
  }

  // Excluir conta com baixa é recusado
  await page.getByRole("checkbox", { name: "Selecionar Honorários contábeis" }).check();
  await page.getByRole("button", { name: "Excluir" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Excluir" }).click();
  await expect(page.getByRole("dialog").getByText(/estorne antes de excluir/)).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Voltar" }).click();
  await page.getByRole("checkbox", { name: "Selecionar Honorários contábeis" }).uncheck();

  // Conta cancelada continua consultável
  await page.getByRole("row", { name: /Aluguel da sala/ }).getByRole("button", { name: "Ver detalhes" }).click();
  await page.getByRole("tab", { name: "Cancelar conta" }).click();
  await page.getByLabel("Motivo").fill("Lançada por engano");
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar conta" }).last().click();
  await expect(page.getByText("Conta cancelada.")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Canceladas/ }).click();
  await expect(page.getByRole("row", { name: /Aluguel da sala/ })).toContainText("Cancelada");

  // O calendário escolhe um intervalo entre duas datas
  const dates = page.getByRole("button", { name: /^Escolher datas/ });
  const day = (iso: string) => page.locator(`[data-day="${iso}"] button`).first();
  await page.getByRole("button", { name: /^Total/ }).click();
  await dates.click();
  await day(today).click();
  await expect(page.getByText(/clique na data final/)).toBeVisible();
  await day(addDays(today, 2)).click();
  // O intervalo já vale no segundo clique
  await expect(dates).toContainText(" até ");
  await expect(page.getByRole("combobox", { name: "Visão por período" })).toContainText("Período");
  await expect(page.getByRole("row", { name: /Honorários contábeis/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Hospedagem da equipe/ })).toHaveCount(0);

  // Para um dia só, há um botão próprio
  await dates.click();
  await day(addDays(today, 2)).click();
  await page.getByRole("button", { name: "Só este dia" }).click();
  await expect(page.getByRole("combobox", { name: "Visão por período" })).toContainText("Dia");
  await expect(total).toContainText("1 conta");
  // De volta ao dia de hoje pelo mesmo calendário (o botão "Hoje" saiu em 18/11)
  await expect(page.getByRole("button", { name: "Hoje", exact: true })).toHaveCount(0);
  await dates.click();
  await day(today).click();
  await page.getByRole("button", { name: "Só este dia" }).click();

  // Exportar traz o que os filtros mostram, em CSV ou em Excel
  await page.getByRole("button", { name: "Exportar" }).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("menuitem", { name: /CSV/ }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^contas-a-pagar-.*\.csv$/);
  const csv = await readFile(await download.path(), "utf-8");
  expect(csv).toContain("Vencimento;Fornecedor;");
  expect(csv).toContain(";Pendente;Nº da conta"); // o número de cada conta, no fim (PF-73)
  expect(csv).toContain("Consultoria de teste");
  await page.getByRole("button", { name: "Exportar" }).click();
  const [excel] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("menuitem", { name: /Excel/ }).click(),
  ]);
  expect(excel.suggestedFilename()).toMatch(/^contas-a-pagar-.*\.xlsx$/);
  // .xlsx é um zip: começa com "PK", e o texto da conta está lá dentro
  const excelFile = await readFile(await excel.path());
  expect(excelFile.subarray(0, 2).toString("latin1")).toBe("PK");
  expect(excelFile.length).toBeGreaterThan(2000);

  // Clicar na conta abre os detalhes, onde dá para editar e ver as baixas
  await page.getByRole("row", { name: /Consultoria de teste/ }).getByText("Consultoria de teste").first().click();
  const opened = page.getByRole("dialog");
  await expect(opened.getByRole("tab", { name: /Baixas/ })).toBeVisible();
  await expect(opened.getByText("Incluído em:")).toBeVisible(); // Detalhes em blocos, como no sistema antigo
  await expect(opened.getByText("Valor líquido:")).toBeVisible();
  // Rótulos e valores alinhados à esquerda
  for (const label of ["Status:", "Incluído em:", "Valor líquido:"]) {
    expect(await opened.getByText(label).evaluate((element) => getComputedStyle(element).textAlign)).toBe("left");
  }
  // O resumo (valor, pago e pendente) fica acima das abas
  await expect(opened.getByText("falta pagar")).toBeVisible();
  await expect(opened.getByText("0% pago", { exact: true })).toBeVisible();
  // Uma linha só, na ordem pedida, abrindo em Detalhes; a baixa se registra dentro da aba Baixas
  await expect(opened.getByRole("tab")).toHaveText([
    "Detalhes",
    "Editar conta",
    "Baixas (0)",
    "Documentos (0)",
    "Cancelar conta",
    "Histórico",
  ]);
  await expect(opened.getByRole("tab", { name: "Detalhes" })).toHaveAttribute("aria-selected", "true");
  await expect(opened.getByRole("button", { name: "Dar baixa" })).toHaveCount(0);
  await opened.getByRole("tab", { name: /Baixas/ }).click();
  await expect(opened.getByRole("button", { name: "Registrar baixa" })).toBeVisible();
  await opened.getByRole("tab", { name: "Editar conta" }).click();
  // Na edição, os valores vêm depois da classificação e antes do documento
  const editPayment = await box(opened.getByRole("combobox", { name: "Forma de pagamento", exact: true }));
  const editGross = await box(opened.getByLabel("Valor principal (R$)", { exact: true }));
  const editDocument = await box(opened.getByRole("combobox", { name: "Documento", exact: true }));
  expect(editGross.y).toBeGreaterThan(editPayment.y);
  expect(editDocument.y).toBeGreaterThan(editGross.y);
  // as Observações saíram (Bruno, 27/11/2026): fica só a descrição, em 2 linhas
  await expect(opened.getByLabel("Observações")).toHaveCount(0);
  // Documentação que chegou menos de 3 dias antes do vencimento (a conta vence hoje) vira aviso na conta
  await opened.getByLabel("Documentação recebida em").fill(today);
  // "Pagar em": a data prevista de pagamento, só para informar
  await opened.getByLabel("Pagar em", { exact: true }).fill(addDays(today, 3));
  await opened.getByRole("button", { name: "Salvar" }).click();
  await expect(page.getByText("Conta alterada.")).toBeVisible();
  await expect(opened.getByText("Documentação atrasada")).toBeVisible();
  await expect(opened.getByText("Pagar em:")).toBeVisible();
  await opened.getByRole("tab", { name: "Histórico" }).click();
  await expect(opened.getByText(/pagar em — → \d{2}\/\d{2}\/\d{4}/)).toBeVisible();

  // Documentos: anexar, baixar o mesmo arquivo, recusar o que não é permitido e tirar com motivo
  await opened.getByRole("tab", { name: /Documentos/ }).click();
  await expect(opened.getByText("Nenhum documento anexado ainda.")).toBeVisible();
  const pdf = Buffer.from("%PDF-1.4\n%nota fiscal fictícia do teste\n");
  await opened.getByRole("combobox", { name: "Tipo do documento" }).click();
  await page.getByRole("option", { name: "Nota fiscal" }).click();
  await opened.getByLabel("Anexar documentos").setInputFiles([
    { name: "nota-fiscal.pdf", mimeType: "application/pdf", buffer: pdf },
    { name: "programa.exe", mimeType: "application/octet-stream", buffer: Buffer.from("MZ") },
    { name: "falso.pdf", mimeType: "application/pdf", buffer: Buffer.from("MZ isto não é um PDF") },
  ]);
  await expect(page.getByText("Documento anexado.")).toBeVisible();
  await expect(opened.getByRole("tab", { name: "Documentos (1)" })).toBeVisible();
  await expect(opened.getByRole("listitem").filter({ hasText: "nota-fiscal.pdf" })).toContainText("Nota fiscal");
  await expect(opened.getByText(/programa\.exe: envie PDF/)).toBeVisible(); // recusado na tela
  await expect(opened.getByText(/falso\.pdf: Envie PDF/)).toBeVisible(); // recusado pelo conteúdo, no servidor
  const [saved] = await Promise.all([
    page.waitForEvent("download"),
    opened.getByRole("button", { name: "Baixar nota-fiscal.pdf" }).click(),
  ]);
  expect(saved.suggestedFilename()).toBe("nota-fiscal.pdf");
  expect(await readFile(await saved.path())).toEqual(pdf);
  await opened.getByRole("tab", { name: "Histórico" }).click();
  await expect(opened.getByText("Documento baixado: nota-fiscal.pdf")).toBeVisible();
  // Renomear e mudar o tipo: o arquivo é o mesmo, a extensão não muda e a trilha guarda os dois
  await opened.getByRole("tab", { name: /Documentos/ }).click();
  await opened.getByRole("button", { name: "Renomear nota-fiscal.pdf" }).click();
  const rename = page.getByRole("dialog", { name: "Renomear documento" });
  await rename.getByLabel("Nome do documento").fill("NF 58 março");
  await rename.getByRole("combobox", { name: "Tipo" }).click();
  await page.getByRole("option", { name: "Boleto" }).click();
  await rename.getByRole("button", { name: "Salvar" }).click();
  await expect(page.getByText("Documento atualizado.")).toBeVisible();
  await expect(opened.getByRole("listitem").filter({ hasText: "NF 58 março.pdf" })).toContainText("Boleto");
  await opened.getByRole("tab", { name: "Histórico" }).click();
  await expect(opened.getByText("Documento renomeado: nota-fiscal.pdf → NF 58 março.pdf")).toBeVisible();
  await expect(opened.getByText(/Tipo do documento mudou: NF 58 março\.pdf \(Nota fiscal → Boleto\)/)).toBeVisible();

  await opened.getByRole("tab", { name: /Documentos/ }).click();
  await opened.getByRole("button", { name: "Tirar NF 58 março.pdf da conta" }).click();
  await opened.getByLabel("Motivo").fill("Nota trocada");
  await opened.getByRole("button", { name: "Tirar documento", exact: true }).click();
  await expect(page.getByText("Documento tirado da conta.")).toBeVisible();
  await opened.getByRole("tab", { name: /Documentos/ }).click();
  await expect(opened.getByText("Nenhum documento anexado ainda.")).toBeVisible();
  await opened.getByRole("tab", { name: "Histórico" }).click();
  await expect(opened.getByText("Documento removido: NF 58 março.pdf — Nota trocada")).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(opened).toHaveCount(0);

  // Reclassificar pede o que muda, e o projeto fica 100%
  await page.getByRole("checkbox", { name: "Selecionar Consultoria de teste" }).check();
  await page.getByRole("button", { name: "Reclassificar" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Reclassificar 1 conta" }).click();
  await expect(page.getByRole("dialog").getByText("Escolha o que vai mudar.")).toBeVisible();
  await choose(page, "Projeto", "PRJ-1790");
  await page.getByRole("dialog").getByRole("button", { name: "Reclassificar 1 conta" }).click();
  await expect(page.getByText("1 conta reclassificada.")).toBeVisible();
  const consultoria = page.getByRole("row", { name: /Consultoria de teste/ });
  await expect(consultoria).toContainText("PRJ-1790");
  await expect(consultoria).not.toContainText("PRJ-1804");

  // Duplicar leva a cópia para o mês seguinte
  await page.getByRole("checkbox", { name: "Selecionar Consultoria de teste" }).check();
  await page.getByRole("button", { name: "Duplicar" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Duplicar" }).click();
  await expect(page.getByText("1 conta duplicada para o mês seguinte.")).toBeVisible();

  // A provisão dá lugar ao real, e o seletor de fornecedor tem busca
  const provision = page.getByRole("row", { name: /Gráfica · PRJ-1804/ });
  await provision.getByRole("button", { name: "Substituir pelo valor real" }).click();
  const replace = page.getByRole("dialog");
  await replace.getByRole("button", { name: "Substituir", exact: true }).click();
  await expect(replace.getByText("Informe o valor real.")).toBeVisible();
  await replace.getByLabel("Valor real (R$)").fill("1.500,00");
  await replace.getByRole("combobox", { name: "Fornecedor" }).click();
  await page.getByLabel("Buscar na lista").fill("exata");
  await page.getByRole("option", { name: /Exata/ }).click();
  await replace.getByRole("button", { name: "Substituir", exact: true }).click();
  await expect(page.getByText(/substituída pelo real de R\$\s1\.500,00/)).toBeVisible();
  await expect(provision).toContainText("substitui a provisão");
  await expect(provision.getByRole("button", { name: "Substituir pelo valor real" })).toHaveCount(0);

  // Os filtros novos mudam a lista, e limpar volta tudo
  await page.getByRole("button", { name: /^Filtros/ }).click();
  const panel = page.getByRole("dialog", { name: "Filtros" });
  await expect(panel.getByRole("combobox", { name: "Plano de contas" })).toBeVisible();
  await panel.getByRole("combobox", { name: "Tipo" }).click();
  await page.getByRole("option", { name: "Provisão" }).click();
  // Mais de uma opção no mesmo filtro: a lista fica aberta, e marcar "Conta real" junto traz tudo
  await page.getByRole("option", { name: "Conta real" }).click();
  await page.keyboard.press("Escape");
  await expect(panel.getByRole("combobox", { name: "Tipo" })).toContainText("Provisão, Conta real");
  // O painel cobre a tela: fecha para conferir a lista por trás dele
  await panel.getByRole("button", { name: /^Ver \d+ contas?$/ }).click();
  await expect(consultoria).toBeVisible();
  await page.getByRole("button", { name: /^Filtros/ }).click();
  await panel.getByRole("combobox", { name: "Tipo" }).click();
  await page.getByRole("option", { name: "Conta real" }).click();
  await page.keyboard.press("Escape");
  await expect(panel.getByRole("combobox", { name: "Tipo" })).toContainText("Provisão");
  // O painel cobre a tela: fecha para conferir a lista por trás dele
  await panel.getByRole("button", { name: /^Ver \d+ contas?$/ }).click();
  await expect(consultoria).toHaveCount(0);
  await page.getByRole("button", { name: /Limpar filtros/ }).click();
  await expect(consultoria).toBeVisible();

  expect(blocked).toEqual([]);
});

test("Importar planilha, colunas, cadastros, projetos e menu lateral", async ({ page }) => {
  const blocked: string[] = [];
  page.on("console", (message) => {
    if (/Content Security Policy/i.test(message.text())) blocked.push(message.text());
  });

  // outra conta: o mesmo código do autenticador não vale duas vezes no mesmo período
  await signIn(page, "cadastros@e2e.invalid");
  await page.goto("/contas-a-pagar");

  // Importar planilha: confere antes, e cria um lançamento por data de pagamento
  const sheetOf = (project: string) => ({
    name: "incentivos-exemplo.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      [
        "Projeto;Plano de contas;Forma de pagamento;Nome;CPF;Chave Pix;Valor;Data da pesquisa",
        `${project};2.02 Incentivos;Pix;Respondente A;000.000.000-00;pessoa-a@exemplo.invalid;120,00;22/10/2026`,
        `${project};2.02 Incentivos;Pix;Respondente B;000.000.000-00;pessoa-b@exemplo.invalid;80,00;26/10/2026`,
        `${project};2.02 Incentivos;Pix;Respondente C;000.000.000-00;pessoa-c@exemplo.invalid;R$ 400;26/10/2026`,
      ].join("\r\n"),
      "utf-8"
    ),
  });
  await page.getByRole("button", { name: "Carregar incentivos" }).click();
  const importer = page.getByRole("dialog");
  await importer.getByRole("button", { name: "Ler planilha" }).click();
  await expect(importer.getByText("Escolha a planilha.")).toBeVisible();
  await importer.getByLabel("Planilha *").setInputFiles(sheetOf("1790"));
  await importer.getByRole("button", { name: "Ler planilha" }).click();
  // Projeto sem prazo não importa linha sem data de pagamento: a planilha precisa trazer a data
  await expect(importer.getByText("A planilha precisa da data de pagamento")).toBeVisible();
  await importer.getByRole("button", { name: "Voltar" }).click();
  // A planilha corrigida, no projeto que tem prazo de incentivo
  await importer.getByLabel("Planilha *").setInputFiles(sheetOf("1804"));
  await importer.getByRole("button", { name: "Ler planilha" }).click();
  await expect(importer.getByText("Use só números no valor")).toBeVisible();
  await expect(importer).not.toContainText("pessoa-a@exemplo.invalid");
  await importer.getByRole("button", { name: "Criar 2 lançamentos com 2 itens" }).click();
  await expect(page.getByText(/2 lançamentos criados, 2 itens/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Filtros/ })).toContainText("1");
  await expect(page.getByRole("row", { name: /Incentivos \(1 pessoa\)/ })).toHaveCount(2);
  // Cada pessoa mostra o dia da pesquisa e como está de pagamento
  await page.getByRole("row", { name: /Incentivos \(1 pessoa\)/ }).first().getByRole("button", { name: "Mostrar os itens" }).click();
  await expect(page.getByRole("columnheader", { name: "Data da pesquisa" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "22/10/2026", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "A pagar", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Esconder os itens" }).click();

  // Colunas e densidade ficam lembradas depois de recarregar. A compacta encolhe as linhas de verdade:
  // menos espaço e a descrição numa linha só (o Bruno não via diferença, 10/12).
  const firstRow = page.locator("[data-tour=lista] tbody tr").first();
  const rowHeight = async () => (await firstRow.boundingBox())?.height ?? 0;
  const comfortable = await rowHeight();
  await page.getByRole("button", { name: "Colunas" }).click();
  await page.getByRole("radio", { name: "Compacta" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Aplicar" }).click();
  await expect.poll(rowHeight).toBeLessThan(comfortable - 10);
  await expect(firstRow.locator("span[title]").first()).toHaveCSS("-webkit-line-clamp", "1");
  await page.reload();
  await page.getByRole("button", { name: "Colunas" }).click();
  await expect(page.getByRole("radio", { name: "Compacta" })).toBeChecked();
  // Limpar seleção volta à disposição normal: as colunas de sempre e a densidade confortável (27/11)
  await page.getByRole("dialog").getByRole("checkbox", { name: "Documento" }).check();
  await page.getByRole("dialog").getByRole("button", { name: "Limpar seleção" }).click();
  await expect(page.getByRole("dialog").getByRole("checkbox", { name: "Documento" })).not.toBeChecked();
  await expect(page.getByRole("dialog").getByRole("checkbox", { name: "Projeto" })).toBeChecked();
  await expect(page.getByRole("radio", { name: "Confortável" })).toBeChecked();
  await page.keyboard.press("Escape");

  // Cadastros: fornecedor com CNPJ conferido, e cadastro em uso só é inativado
  await page.getByRole("button", { name: "Cadastros" }).click();
  await page.getByRole("link", { name: "Fornecedores" }).click();
  await expect(page.getByRole("heading", { name: "Cadastros" })).toBeVisible();
  await page.getByRole("button", { name: "Novo fornecedor" }).click();
  const supplier = page.getByRole("dialog");
  await supplier.getByLabel("Apelido *").fill("Teste Ltda");
  await supplier.getByLabel("Nome / razão social *").fill("Fornecedor de Teste Ltda");
  await supplier.getByLabel("CNPJ").fill("11.222.333/0001-82");
  await supplier.getByRole("button", { name: "Cadastrar" }).click();
  await expect(supplier.getByRole("alert")).toContainText("CNPJ inválido. Confira os dígitos");
  await supplier.getByLabel("CNPJ").fill("11.222.333/0001-81");
  await supplier.getByRole("button", { name: "Cadastrar" }).click();
  await expect(page.getByText("Cadastro criado.")).toBeVisible();
  await page.getByLabel("Buscar em fornecedores").fill("teste ltda");
  const created = page.getByRole("row", { name: /Teste Ltda/ });
  await expect(created).toContainText("Fornecedor de Teste Ltda");
  await created.getByRole("button", { name: /^Inativar/ }).click();
  await expect(created).toContainText("Inativo");
  await created.getByRole("button", { name: /^Excluir/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Excluir" }).click();
  await expect(created).toHaveCount(0);

  // A janela do projeto tem só o cadastro (ver testes-16-11): o tipo e o incentivo saíram em 18/11
  await page.getByRole("link", { name: "Projetos" }).click();
  await page.getByRole("button", { name: "Editar PRJ-1790" }).click();
  await expect(page.getByRole("dialog").getByRole("combobox", { name: "Cliente *" })).toBeVisible();
  await expect(page.getByRole("dialog").getByText("Tem incentivo?")).toHaveCount(0);
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar" }).click();

  // O menu recolhe, continua navegável e lembra da escolha
  await page.getByRole("button", { name: "Recolher menu" }).click();
  await expect(page.getByRole("link", { name: "Fornecedores" })).toBeHidden();
  await page.reload();
  await expect(page.getByRole("button", { name: "Expandir menu" })).toBeVisible();
  await page.getByRole("link", { name: "Início" }).click();
  await expect(page.getByRole("heading", { name: /^(Bom dia|Boa tarde|Boa noite), / })).toBeVisible();
  await page.getByRole("button", { name: "Expandir menu" }).click();
  await expect(page.getByRole("link", { name: "Fornecedores" })).toBeVisible();

  // Ctrl+B recolhe e abre; com Shift o atalho é do navegador e o menu não muda
  await page.keyboard.press("Control+Shift+B");
  await page.keyboard.press("Control+b");
  await expect(page.getByRole("link", { name: "Fornecedores" })).toBeHidden();
  await page.keyboard.press("Control+b");
  await expect(page.getByRole("link", { name: "Fornecedores" })).toBeVisible();

  expect(blocked).toEqual([]);
});

test("Carregar incentivos de vários projetos na mesma planilha", async ({ page }) => {
  // outra conta: o mesmo código do autenticador não vale duas vezes no mesmo período
  await signIn(page, "importacao@e2e.invalid");
  await page.goto("/contas-a-pagar");
  const sheet = [
    "Nome;Valor;Data de pagamento;Projeto;Plano de contas;Forma de pagamento;Empresa;Unidade;Chave Pix",
    "Respondente A;100,00;19/11/2026;1804;2.02 Incentivos;Pix;PPlus;Consumo SP;a@exemplo.invalid",
    "Respondente B;50,00;19/11/2026;1790;2.02 Incentivos;Pix;MC;Matriz;b@exemplo.invalid",
    "Respondente C;70,00;27/11/2026;PRJ-1804;2.02 Incentivos;Pix;PPlus;CATI Curitiba;c@exemplo.invalid",
    "Respondente D;30,00;27/11/2026;9999;2.02 Incentivos;Pix;PPlus;Consumo SP;d@exemplo.invalid",
  ].join("\r\n");
  await page.getByRole("button", { name: "Carregar incentivos" }).click();
  const importer = page.getByRole("dialog");
  // Empresa e unidade vêm da planilha, linha a linha; o centro de custo, do cadastro do projeto
  await importer.getByLabel("Planilha *").setInputFiles({
    name: "incentivos-varios-projetos.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(sheet, "utf-8"),
  });

  // Entram todos os projetos que a planilha trouxer
  await importer.getByRole("button", { name: "Ler planilha" }).click();
  await expect(importer.getByText("PRJ-1790, PRJ-1804")).toBeVisible();
  await expect(importer.getByText("Projeto 9999 não existe")).toBeVisible();
  // Cada combinação de projeto, empresa e unidade vira um lançamento, com a classificação à mostra
  await expect(importer.getByText("por classificação e data de pagamento")).toBeVisible();
  await expect(importer.getByText("MC · Matriz · Campo").first()).toBeVisible();
  await importer.getByRole("button", { name: "Criar 3 lançamentos com 3 itens" }).click();
  await expect(page.getByText(/3 lançamentos criados, 3 itens/)).toBeVisible();
  // O banco é compartilhado com os outros testes: confere só as datas desta planilha.
  // (Não é 20/11: é feriado nacional, e a data de pagamento da planilha em feriado vai para o próximo dia útil.)
  const created = page.getByRole("row", { name: /Incentivos \(1 pessoa\)/ });
  await expect(created.filter({ hasText: "19/11/2026" })).toHaveCount(2);
  await expect(created.filter({ hasText: "27/11/2026" })).toHaveCount(1);
});

test("Acréscimos, descontos e impostos: lançar pelos botões, ver o líquido e editar", async ({ page }) => {
  await signIn(page, "ajustes@e2e.invalid");
  await page.goto("/contas-a-pagar");
  await page.getByRole("combobox", { name: "Visão por período" }).click();
  await page.getByRole("option", { name: "Tudo" }).click();

  await page.getByRole("button", { name: "Nova conta a pagar" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Vencimento *").fill("2027-03-15");
  await form.getByLabel("Valor principal (R$) *").fill("1.000,00");
  await choose(page, "Fornecedor *", /Exata/);
  await choose(page, "Plano de contas *", /Serviços de terceiros/);
  await form.getByLabel("Descrição *").fill("Conta com ajustes");
  await choose(page, "Projeto *", /PRJ-1804/); // toda conta tem projeto
  await choose(page, "Unidade *", /Consumo SP · PPlus/); // a empresa vem da unidade
  await choose(page, "Centro de custo *", "Administrativo");
  await choose(page, "Forma de pagamento *", "Pix");

  // Os três botões abrem a mesma janela, com os campos fixos do sistema antigo; o total fica só para leitura
  await expect(form.getByLabel("(+) Total de acréscimos")).toHaveValue(/0,00/);
  await form.getByRole("button", { name: "Acréscimos" }).click();
  const values = page.getByRole("dialog", { name: "Acréscimos, descontos e impostos" });
  await values.getByRole("button", { name: "Salvar", exact: true }).click(); // tudo vazio: nada a conferir
  await form.getByRole("button", { name: "Acréscimos" }).click();
  // O cursor começa no grupo do botão clicado
  await expect(values.getByLabel("Juros", { exact: true })).toBeFocused();
  await values.getByLabel("Multa", { exact: true }).fill("20,00");
  await values.getByLabel("Juros", { exact: true }).fill("5,00");
  await expect(values.getByText(/Total:\s*R\$\s25,00/)).toBeVisible();
  await values.getByLabel("Desconto", { exact: true }).fill("50,00");
  await values.getByLabel("ISS", { exact: true }).fill("30,00");
  await values.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(form.getByLabel("(+) Total de acréscimos")).toHaveValue(/25,00/);
  // 1.000,00 + 25,00 − 50,00 − 30,00
  await expect(form.getByLabel("Valor líquido")).toHaveValue(/945,00/);
  await form.getByRole("button", { name: "Lançar conta" }).click();

  // A lista mostra o líquido, e a conta aberta mostra o valor principal, os três totais e as linhas
  await page.getByLabel("Buscar conta, fornecedor, NF, projeto ou valor").fill("Conta com ajustes");
  const row = page.getByRole("row", { name: /Conta com ajustes/ });
  await expect(row).toContainText(/R\$\s945,00/);
  await row.getByText("Conta com ajustes").first().click();
  const opened = page.getByRole("dialog");
  await expect(opened.getByText("Valor principal:")).toBeVisible();
  await expect(opened.getByText("Valor principal:").locator("xpath=following-sibling::dd[1]")).toContainText(/R\$\s1\.000,00/);
  await expect(opened.getByText("Valor líquido:").locator("xpath=following-sibling::dd[1]")).toContainText(/R\$\s945,00/);
  await expect(opened.getByText(/Juros R\$\s5,00 · Multa R\$\s20,00/)).toBeVisible();
  await expect(opened.getByText(/ISS R\$\s30,00/)).toBeVisible();

  // Editar abre com o valor principal (não o líquido) e as linhas já lançadas
  await opened.getByRole("tab", { name: "Editar conta" }).click();
  await expect(opened.getByLabel("Valor principal (R$)")).toHaveValue("1000,00");
  await expect(opened.getByLabel("(−) Total de impostos")).toHaveValue(/30,00/);
  // Desconto que zera o valor é barrado na hora
  await opened.getByRole("button", { name: /Descontos/ }).click();
  const editValues = page.getByRole("dialog", { name: "Acréscimos, descontos e impostos" });
  // A janela abre com o que já foi lançado
  await expect(editValues.getByLabel("ISS", { exact: true })).toHaveValue("30,00");
  await expect(editValues.getByLabel("Desconto", { exact: true })).toBeFocused();
  await editValues.getByLabel("Desconto", { exact: true }).fill("2.000,00");
  await editValues.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(opened.getByText(/valor líquido precisa ser maior que zero/).first()).toBeVisible();
  await opened.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(opened.getByText(/valor líquido precisa ser maior que zero/).first()).toBeVisible();
  // Volta o desconto e tira o imposto
  await opened.getByRole("button", { name: /Descontos/ }).click();
  await editValues.getByLabel("Desconto", { exact: true }).fill("50,00");
  await editValues.getByLabel("ISS", { exact: true }).fill("");
  await editValues.getByRole("button", { name: "Salvar", exact: true }).click();
  await opened.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(page.getByText("Conta alterada.")).toBeVisible();
  await opened.getByRole("tab", { name: "Histórico" }).click();
  await expect(opened.getByText("Alterada: impostos R$ 30,00 → R$ 0,00")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("row", { name: /Conta com ajustes/ })).toContainText(/R\$\s975,00/);

  // Imprimir resultados: busca tudo o que os filtros trazem e abre a impressão; na folha só sai o relatório
  await page.evaluate(() => {
    const flags = window as unknown as { printed?: number };
    window.print = () => {
      flags.printed = (flags.printed ?? 0) + 1;
    };
  });
  await page.getByRole("button", { name: "Imprimir resultados" }).click();
  await page.waitForFunction(() => (window as unknown as { printed?: number }).printed === 1);
  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("heading", { name: /^Contas a pagar · / })).toBeVisible();
  await expect(page.getByRole("row", { name: /Conta com ajustes.*975,00/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /^Total/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Contas a receber/ })).toBeHidden(); // o menu não sai no papel
  await page.emulateMedia({ media: "screen" });
  await expect(page.getByRole("heading", { name: /^Contas a pagar · / })).toBeHidden(); // e a folha some da tela
});
