import { expect, test } from "@playwright/test";
import { box, signIn } from "./fixtures";

// CNPJs inventados da consulta de mentira (CNPJ_LOOKUP_MODE=simulated):
const GRAFICA = "11.444.777/0001-61"; // baixada na Receita
const MEI = "12.345.678/0001-95"; // razão social com CPF no fim
const ALFA = "11.222.333/0001-81"; // ativa
const SEM_CADASTRO = "99.887.766/0001-05"; // a Receita não conhece

test("cadastros: o CNPJ preenche nome e apelido pela Receita, e tudo continua editável", async ({ page }) => {
  await signIn(page, "cnpj@e2e.invalid");

  // O menu de Cadastros na ordem pedida, e sem escolher o tipo abre o primeiro (Empresas)
  await page.goto("/cadastros");
  await expect(page.getByRole("button", { name: "Nova empresa" })).toBeVisible();
  const menu = [
    "Empresas",
    "Unidades",
    "Centros de custo",
    "Clientes",
    "Fornecedores",
    "Plano de contas",
    "Projetos",
    "Contas bancárias",
    "Formas de pagamento",
  ];
  const tops: number[] = [];
  for (const name of menu) tops.push((await box(page.getByRole("link", { name, exact: true }))).y);
  expect(tops).toEqual([...tops].sort((a, b) => a - b));

  // As três ações (editar, inativar e excluir) aparecem em todas as linhas; com lançamentos, o excluir explica
  await page.goto("/cadastros?aba=suppliers");
  const editButtons = page.getByRole("button", { name: /^Editar / });
  await expect(editButtons.first()).toBeVisible();
  const lines = await editButtons.count();
  await expect(page.getByRole("button", { name: /^(Inativar|Reativar) / })).toHaveCount(lines);
  await expect(page.getByRole("button", { name: /^Excluir / })).toHaveCount(lines);
  const inUse = page.getByRole("row", { name: /Ponto Certo/ });
  await inUse.getByRole("button", { name: /^Excluir / }).click();
  await expect(page.getByText(/tem lançamentos: inative em vez de excluir/)).toBeVisible();
  await expect(inUse).toHaveCount(1);

  // Fornecedor: a busca começa pelo CNPJ e preenche sozinha quando ele fecha
  await page.goto("/cadastros?aba=suppliers");
  // No alto da aba: o que a busca mostra e o total de cadastros da aba (com ativos e inativos)
  const total = page.getByRole("group", { name: "Total de fornecedores" });
  const showing = page.getByRole("group", { name: "Exibindo", exact: true });
  await expect(total.getByText(/^\d+$/)).toBeVisible();
  const before = Number(await total.getByText(/^\d+$/).innerText());
  // Ativos e Inativos são cards à parte, e a soma dos dois é o total
  const activeCard = page.getByRole("group", { name: "Ativos", exact: true });
  const inactiveCard = page.getByRole("group", { name: "Inativos", exact: true });
  const activeBefore = Number(await activeCard.getByText(/^\d+$/).innerText());
  expect(activeBefore + Number(await inactiveCard.getByText(/^\d+$/).innerText())).toBe(before);
  await expect(showing.getByText(/^\d+$/)).toHaveText(String(before));
  await page.getByLabel("Buscar em fornecedores").fill("nada-assim-existe");
  await expect(showing.getByText(/^\d+$/)).toHaveText("0");
  await expect(total.getByText(/^\d+$/)).toHaveText(String(before)); // o total não depende da busca
  await page.getByLabel("Buscar em fornecedores").fill("");

  await page.getByRole("button", { name: "Novo fornecedor" }).click();
  const supplier = page.getByRole("dialog");
  await supplier.getByLabel("CNPJ").fill(GRAFICA);
  await expect(supplier.getByLabel("Nome / razão social *")).toHaveValue("GRAFICA EXEMPLO LTDA");
  await expect(supplier.getByLabel("Apelido *")).toHaveValue("Grafica Exemplo Ltda");
  // empresa baixada na Receita: a tela avisa, mas deixa cadastrar
  await expect(supplier.getByRole("status")).toContainText("Situação na Receita: BAIXADA");
  // as informações são editáveis, e o código é opcional
  await supplier.getByLabel("Apelido *").fill("Gráfica Exemplo");
  // o código é gerado pelo sistema: o campo só mostra
  await expect(supplier.getByLabel("Código", { exact: true })).toBeDisabled();
  await supplier.getByRole("button", { name: "Cadastrar" }).click();
  await expect(page.getByText("Cadastro criado.")).toBeVisible();
  await expect(total.getByText(/^\d+$/)).toHaveText(String(before + 1));
  await expect(activeCard.getByText(/^\d+$/)).toHaveText(String(activeBefore + 1)); // o novo nasce ativo
  const row = page.getByRole("row", { name: /Gráfica Exemplo/ });
  await expect(row.getByRole("cell").first()).toHaveText(/^\d{4}$/); // 0001, 0002...
  await expect(row).toContainText("GRAFICA EXEMPLO LTDA");
  // a lista é como a do sistema antigo, com o tipo e o CNPJ na coluna Documentos
  await expect(page.getByRole("columnheader")).toHaveText([
    "Código",
    "Apelido",
    "Nome",
    "Fones",
    "Emails",
    "Documentos",
    "Infos",
    "Ações",
  ]);
  await expect(row).toContainText("PJ11.444.777/0001-61");
  await row.getByRole("button", { name: "Editar GRAFICA EXEMPLO LTDA" }).click();
  await expect(page.getByRole("dialog").getByLabel("CNPJ")).toHaveValue("11.444.777/0001-61");
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar" }).click();

  // O que a pessoa já escreveu a consulta automática não troca; o botão Buscar troca
  await page.getByRole("button", { name: "Novo fornecedor" }).click();
  const second = page.getByRole("dialog");
  await second.getByLabel("Nome / razão social *").fill("Meu nome do jeito que eu quero");
  await second.getByLabel("CNPJ").fill(ALFA);
  await expect(second.getByRole("status")).toContainText("Dados da Receita preenchidos");
  await expect(second.getByLabel("Nome / razão social *")).toHaveValue("Meu nome do jeito que eu quero");
  await expect(second.getByLabel("Apelido *")).toHaveValue("Alfa Pesquisas"); // vazio: a consulta completou
  await second.getByRole("button", { name: "Buscar" }).click();
  await expect(second.getByLabel("Nome / razão social *")).toHaveValue("ALFA PESQUISAS LTDA");
  await second.getByRole("button", { name: "Cancelar" }).click();

  // CNPJ que a Receita não conhece: avisa e deixa preencher à mão
  await page.getByRole("button", { name: "Novo fornecedor" }).click();
  const unknown = page.getByRole("dialog");
  await unknown.getByLabel("CNPJ").fill(SEM_CADASTRO);
  await expect(unknown.getByRole("status")).toContainText("CNPJ não encontrado na Receita");
  await expect(unknown.getByLabel("Nome / razão social *")).toHaveValue("");
  await unknown.getByRole("button", { name: "Cancelar" }).click();

  // Pessoa física: sem documento (o CPF não é guardado), e trocar o tipo limpa o CNPJ
  await page.getByRole("button", { name: "Novo fornecedor" }).click();
  const person = page.getByRole("dialog");
  await expect(person.getByRole("combobox", { name: "Tipo" })).toContainText("Pessoa jurídica");
  await person.getByLabel("CNPJ").fill(ALFA);
  await person.getByRole("combobox", { name: "Tipo" }).click();
  await page.getByRole("option", { name: "Pessoa física" }).click();
  await expect(person.getByLabel("CNPJ")).toBeDisabled();
  await expect(person.getByLabel("CNPJ")).toHaveValue("");
  await expect(person.getByRole("button", { name: "Buscar" })).toBeDisabled();
  await expect(person.getByRole("status")).toContainText("o CPF não é guardado");
  await person.getByLabel("Apelido *").fill("João Autônomo");
  await person.getByLabel("Nome / razão social *").fill("João da Silva Autônomo");
  await person.getByRole("button", { name: "Cadastrar" }).click();
  await page.getByRole("button", { name: "Editar João da Silva Autônomo" }).click();
  await expect(page.getByRole("dialog").getByRole("combobox", { name: "Tipo" })).toContainText("Pessoa física");
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar" }).click();

  // Unidade: o código também é gerado, e o do sistema antigo fica à parte. A lista é como a de lá
  // (Empresa | Unidade | Código | Infos | Ações), com o código antigo na coluna Código (24/11).
  await page.goto("/cadastros?aba=units");
  await expect(page.getByRole("columnheader")).toHaveText(["Empresa", "Unidade", "Código", "Infos", "Ações"]);
  await page.getByRole("button", { name: "Nova unidade" }).click();
  const unit = page.getByRole("dialog");
  await expect(unit.getByLabel("Código", { exact: true })).toBeDisabled();
  await unit.getByRole("combobox", { name: "Empresa *" }).click();
  await page.getByRole("option", { name: "PPlus" }).click();
  await unit.getByLabel("Código no sistema antigo").fill("UN9");
  await unit.getByLabel("Nome *").fill("Unidade do teste de cadastros");
  await unit.getByLabel("IE (inscrição estadual)").fill("123456789");
  await unit.getByRole("button", { name: "Cadastrar" }).click();
  await expect(page.getByRole("row", { name: /Unidade do teste de cadastros/ }).getByRole("cell")).toHaveText([
    "PPlus",
    "Unidade do teste de cadastros",
    "UN9",
    "Ativo",
    "",
  ]);
  // um CPF no lugar do CNPJ é recusado: ele não é guardado
  await page.getByRole("button", { name: "Editar Unidade do teste de cadastros" }).click();
  const editUnit = page.getByRole("dialog");
  await expect(editUnit.getByLabel("Código", { exact: true })).toHaveValue(/^\d{4}$/);
  await editUnit.getByLabel("CNPJ").fill("529.982.247-25");
  await editUnit.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(editUnit.getByRole("alert")).toContainText("Por enquanto, só CNPJ: CPF não é guardado aqui");
  await editUnit.getByRole("button", { name: "Cancelar" }).click();

  // Centro de custo em árvore: principal e sub-centro, com o código gerado (001 e 001.001)
  await page.goto("/cadastros?aba=costCenters");
  await page.getByRole("button", { name: "Novo centro de custo" }).click();
  const principal = page.getByRole("dialog");
  await expect(principal.getByLabel("Código", { exact: true })).toBeDisabled();
  // abre como centro principal: o Superior só aparece para sub-centro
  await expect(principal.getByRole("combobox", { name: "Tipo" })).toContainText("Centro principal");
  await expect(principal.getByRole("combobox", { name: "Superior *" })).toHaveCount(0);
  await principal.getByLabel("Nome *").fill("Centro do teste de cadastros");
  await principal.getByRole("button", { name: "Cadastrar" }).click();
  const principalRow = page.getByRole("row", { name: /Centro do teste de cadastros/ });
  await expect(principalRow.getByRole("cell").first()).toHaveText(/^\d{3}$/);
  const centerCode = (await principalRow.getByRole("cell").first().innerText()).trim();
  await page.getByRole("button", { name: "Novo centro de custo" }).click();
  const sub = page.getByRole("dialog");
  await sub.getByRole("combobox", { name: "Tipo" }).click();
  await page.getByRole("option", { name: "Sub-centro" }).click();
  // sub-centro sem superior não salva
  await sub.getByLabel("Nome *").fill("Sub do teste");
  await sub.getByRole("button", { name: "Cadastrar" }).click();
  await expect(sub.getByText("Escolha o centro principal em que o sub-centro fica.")).toBeVisible();
  await sub.getByRole("combobox", { name: "Superior *" }).click();
  await page.getByRole("option", { name: `${centerCode} · Centro do teste de cadastros` }).click();
  await sub.getByRole("button", { name: "Cadastrar" }).click();
  const subRow = page.getByRole("row", { name: /Sub do teste/ });
  await expect(subRow.getByRole("cell").first()).toHaveText(`${centerCode}.001`);
  // o sub-centro fica embaixo do principal, e o superior não se muda na edição
  expect((await box(subRow)).y).toBeGreaterThan((await box(principalRow)).y);
  await subRow.getByRole("button", { name: /^Editar / }).click();
  await expect(page.getByRole("dialog").getByLabel("Superior")).toBeDisabled();
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar" }).click();
  // com sub-centros, o principal não se exclui: o botão explica
  await principalRow.getByRole("button", { name: /^Excluir / }).click();
  await expect(page.getByText(/tem lançamentos ou sub-centros: inative em vez de excluir/)).toBeVisible();

  // Cliente MEI: o CPF que vem no fim da razão social nunca chega à tela. A lista é como a do sistema
  // antigo, com telefones e e-mails cada um na sua coluna (24/11)
  await page.goto("/cadastros?aba=customers");
  await expect(page.getByRole("columnheader")).toHaveText(["Código", "Apelido", "Nome", "Fones", "Emails", "Infos", "Ações"]);
  await page.getByRole("button", { name: "Novo cliente" }).click();
  const customer = page.getByRole("dialog");
  await customer.getByLabel("CNPJ").fill(MEI);
  await expect(customer.getByLabel("Nome / razão social *")).toHaveValue("MARIA EXEMPLO DA SILVA");
  expect(await customer.getByLabel("Nome / razão social *").inputValue()).not.toMatch(/\d{11}/);
  await customer.getByRole("button", { name: "Cadastrar" }).click();
  await expect(page.getByText("Cadastro criado.")).toBeVisible();

  // Cliente em etapas: Principal (obrigatória), Endereço e Documentos (opcionais)
  await page.getByRole("button", { name: "Novo cliente" }).click();
  const steps = page.getByRole("dialog");
  // CNPJ válido que a consulta de teste não conhece: o nome vem à mão
  await steps.getByLabel("CNPJ").fill("00.000.000/0001-91");
  await steps.getByRole("button", { name: "Avançar" }).click();
  await expect(steps.getByText("Preencha o apelido e o nome antes de avançar.")).toBeVisible();
  await steps.getByLabel("Nome / razão social *").fill("Cliente em etapas Ltda");
  await steps.getByLabel("Apelido *").fill("Cliente em etapas");
  await steps.getByLabel("IE (inscrição estadual)").fill("123456789");
  await steps.getByLabel("Fone 1: DDD").fill("41");
  await steps.getByLabel("Fone 1: número").fill("99999-0000");
  await steps.getByLabel("E-mail alternativo").fill("financeiro@alfa.example");
  await steps.getByLabel("Observações").fill("Paga todo dia 10");
  await steps.getByRole("button", { name: "Avançar" }).click();
  await expect(steps.getByText("O endereço é opcional")).toBeVisible();
  await steps.getByLabel("CEP").fill("80010000");
  await expect(steps.getByLabel("CEP")).toHaveValue("80010-000");
  await steps.getByLabel("Endereço", { exact: true }).fill("Rua XV de Novembro");
  await steps.getByLabel("Número", { exact: true }).fill("100");
  await steps.getByLabel("Cidade").fill("Curitiba");
  await steps.getByRole("combobox", { name: "UF" }).click();
  await page.getByRole("option", { name: "PR", exact: true }).click();
  await steps.getByRole("button", { name: "Salvar e anexar documentos" }).click();
  // os documentos precisam do cadastro salvo: ele já aparece na lista, e a janela segue aberta
  await expect(steps.getByText("Nenhum documento anexado ainda.")).toBeVisible();
  await expect(page.getByRole("row", { name: /Cliente em etapas/, includeHidden: true })).toBeVisible();
  await steps.getByLabel("Anexar documentos").setInputFiles({
    name: "contrato-alfa.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4\n%contrato fictício do teste\n"),
  });
  await expect(page.getByText("Documento anexado.")).toBeVisible();
  await expect(steps.getByRole("listitem").filter({ hasText: "contrato-alfa.pdf" })).toBeVisible();
  await steps.getByRole("button", { name: "Concluir" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  // tudo foi guardado; com documento, o cliente não se exclui
  const stepsRow = page.getByRole("row", { name: /Cliente em etapas/ });
  await stepsRow.getByRole("button", { name: /^Editar / }).click();
  const reopened = page.getByRole("dialog");
  await expect(reopened.getByLabel("IE (inscrição estadual)")).toHaveValue("123456789");
  await expect(reopened.getByLabel("Fone 1: número")).toHaveValue("99999-0000");
  await reopened.getByRole("button", { name: "Avançar" }).click();
  await expect(reopened.getByLabel("CEP")).toHaveValue("80010-000");
  await expect(reopened.getByLabel("Cidade")).toHaveValue("Curitiba");
  await expect(reopened.getByRole("combobox", { name: "UF" })).toContainText("PR");
  await page.keyboard.press("Escape");
  await stepsRow.getByRole("button", { name: /^Excluir / }).click();
  await expect(page.getByText(/tem lançamentos ou documentos: inative em vez de excluir/)).toBeVisible();

  // Empresa do Grupo: os mesmos campos, e o CNPJ não repete entre as ativas
  await page.goto("/cadastros?aba=companies");
  await page.getByRole("button", { name: "Nova empresa" }).click();
  const company = page.getByRole("dialog");
  await company.getByLabel("CNPJ").fill(ALFA);
  await expect(company.getByLabel("Nome / razão social *")).toHaveValue("ALFA PESQUISAS LTDA");
  await expect(company.getByLabel("Código", { exact: true })).toBeDisabled();
  // a empresa do P+ Connect que ela é: os projetos do Connect dessa empresa entram nela (ADR 0031)
  await company.getByRole("combobox", { name: "Empresa no P+ Connect" }).click();
  await page.getByRole("option", { name: "IHEA" }).click();
  await company.getByRole("button", { name: "Cadastrar" }).click();
  await expect(page.getByText("Cadastro criado.")).toBeVisible();
  const companyRow = page.getByRole("row", { name: /Alfa Pesquisas/ });
  await expect(companyRow.getByRole("cell").first()).toHaveText(/^\d{4}$/);
  await expect(companyRow).toContainText("11.222.333/0001-81");
  await expect(companyRow).toContainText("IHEA"); // a coluna No P+ Connect
  await page.getByRole("button", { name: "Nova empresa" }).click();
  const again = page.getByRole("dialog");
  await again.getByLabel("CNPJ").fill(ALFA);
  await again.getByLabel("Nome / razão social *").fill("Outra com o mesmo CNPJ");
  await again.getByRole("button", { name: "Cadastrar" }).click();
  await expect(again.getByRole("alert")).toContainText("Já existe uma empresa ativa com esse documento");
  await again.getByRole("button", { name: "Cancelar" }).click();

  // Os projetos do Connect com empresa ligada entram com o botão (ADR 0031); o Connect simulado não tem nenhum
  await page.goto("/cadastros?aba=projects");
  await page.getByRole("button", { name: "Atualizar do Connect" }).click();
  await expect(page.getByText("Nenhum projeto novo do Connect (0 lidos).")).toBeVisible();

  // Os cabeçalhos ordenam (um clique ordena, o seguinte inverte) e o sub-centro fica embaixo do principal
  await page.goto("/cadastros?aba=costCenters");
  const rowsOf = () => page.getByRole("row").filter({ has: page.getByRole("button", { name: /^Editar / }) });
  const nameHeader = page.getByRole("columnheader", { name: "Nome" });
  await nameHeader.getByRole("button").click();
  await expect(nameHeader).toHaveAttribute("aria-sort", "ascending");
  await expect(rowsOf().first()).toContainText("Administrativo");
  await nameHeader.getByRole("button").click();
  await expect(nameHeader).toHaveAttribute("aria-sort", "descending");
  await expect(rowsOf().first()).toContainText("Tecnologia");
  const ordered = await rowsOf().allInnerTexts();
  const principalAt = ordered.findIndex((text) => text.includes("Centro do teste de cadastros"));
  expect(principalAt).toBeGreaterThanOrEqual(0);
  expect(ordered[principalAt + 1]).toContain("Sub do teste");

  // Nas escolhas dos lançamentos, o centro de custo vem com o código e o caminho
  await page.goto("/contas-a-pagar");
  await page.getByRole("button", { name: "Nova conta a pagar" }).click();
  await page.getByRole("dialog").getByRole("combobox", { name: "Centro de custo *" }).click();
  await expect(
    page.getByRole("option", { name: `${centerCode}.001 · Centro do teste de cadastros › Sub do teste` })
  ).toBeVisible();

  // Plano de contas em árvore, como no sistema antigo (24/11): o grupo em destaque, com as contas dele
  // embaixo; o grupo não recebe lançamento
  await page.goto("/cadastros?aba=categories");
  await expect(page.getByRole("columnheader")).toHaveText(["Tipo", "Plano de contas", "Código", "Linha do DRE", "Infos", "Ações"]);
  await page.getByRole("button", { name: "Novo grupo" }).click();
  const group = page.getByRole("dialog");
  await expect(group.getByRole("heading", { name: "Cadastrar grupo" })).toBeVisible();
  await group.getByLabel("Código *").fill("900");
  await group.getByLabel("Nome *").fill("Grupo do teste de cadastros");
  await group.getByRole("combobox", { name: "Linha do DRE" }).click();
  await page.getByRole("option", { name: "Custos dos serviços" }).click();
  await group.getByRole("button", { name: "Cadastrar" }).click();
  await page.getByRole("button", { name: "Nova conta", exact: true }).click();
  const account = page.getByRole("dialog");
  await account.getByLabel("Código *").fill("900.001");
  await account.getByLabel("Nome *").fill("Conta do teste no grupo");
  await account.getByRole("combobox", { name: "Grupo" }).click();
  await page.getByRole("option", { name: "900 Grupo do teste de cadastros" }).click();
  await account.getByRole("button", { name: "Cadastrar" }).click();
  await page.getByLabel("Buscar em plano de contas").fill("teste");
  const planRows = page.getByRole("row").filter({ has: page.getByRole("button", { name: /^Editar / }) });
  await expect(planRows).toHaveCount(2);
  await expect(planRows.nth(0)).toContainText("Grupo do teste de cadastros");
  await expect(planRows.nth(1)).toContainText("Conta do teste no grupo");
  await expect(planRows.nth(1)).toContainText("900.001");
  // sem linha própria, a conta mostra a do grupo
  await expect(planRows.nth(0)).toContainText("Custos dos serviços");
  await expect(planRows.nth(1)).toContainText("Custos dos serviços");
});
