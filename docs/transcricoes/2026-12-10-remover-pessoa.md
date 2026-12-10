# 10/12/2026 · Remover pessoa em Acessos

Pedido do Bruno, com a imagem da aba **Acessos → Pessoas e telas** (botões Nível, Telas, Senha e Empresas em cada linha):

> "eu quero ter a opção de remover usuário também"

Hoje não dá para tirar uma pessoa pela tela. O spec já previa desativar a conta (Regras 4 e 5), mas sem tela, e a mensagem do cadastro prometia uma "reativação pelo comando do servidor" que não existia.

O que foi feito, do jeito mais seguro e sem nova pergunta (Ajuste de 10/12 do [spec de acesso](../specs/acesso-e-auditoria.md)):

- **Remover** desativa a conta, sem apagar, porque o nome da pessoa está no histórico, nas baixas e na auditoria.
- Só o super admin remove, como cadastrar e mudar o nível (07/12), com o código do autenticador.
- Ninguém remove a própria conta nem a de um super admin, e o último admin ativo não sai.
- `make reativar-conta` desfaz uma remoção pelo servidor.
