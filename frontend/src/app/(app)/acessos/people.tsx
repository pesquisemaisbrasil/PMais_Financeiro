"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { ErrorBox, Field, FormError, TD, TH, Tag } from "@/components/finance";
import { SortHead, useSort } from "@/components/RecordParts";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  ApiError,
  addPerson,
  listPeople,
  removePerson,
  resetPersonPassword,
  setPersonCompanies,
  setPersonRole,
  setPersonScreens,
  type PeopleList,
  type PersonRow,
  type ScreenRole,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { arrange } from "@/lib/sort";
import { useFormAction } from "@/lib/use-form-action";

const ROLE_COLORS: Record<string, "roxo" | "azul" | "cinza"> = { superadmin: "roxo", admin: "azul", financeiro: "cinza" };

/** Telas bloqueadas ordenam pela quantidade: primeiro quem não tem nenhuma. */
type Column = "name" | "role" | "screens" | "companies";

/** Os níveis que a tela dá (07/12/2026): o Super admin continua no comando do servidor. */
const ROLE_CHOICES: { value: ScreenRole; label: string; hint: string }[] = [
  { value: "financeiro", label: "Usuário", hint: "Usa as telas e as empresas liberadas para ele." },
  {
    value: "admin",
    label: "Admin",
    hint: "Também libera computadores, reabre mês fechado e muda as telas, as empresas e a senha dos usuários.",
  },
];

/**
 * Aba "Pessoas e telas" do Acessos (Bruno, 19/11/2026): o nível de cada pessoa, as telas que ela não vê e as empresas
 * que ela vê (27/11/2026). Admin muda os usuários; o super admin, também os admins. As empresas, só quem vê todas muda.
 * Cadastrar pessoa e mudar o nível (07/12/2026) e remover (10/12/2026): só o super admin.
 */
export function PeopleAdmin({ myRole }: { myRole: string }) {
  const [data, setData] = useState<PeopleList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<PersonRow | null>(null);
  const [choosing, setChoosing] = useState<PersonRow | null>(null);
  const [resetting, setResetting] = useState<PersonRow | null>(null);
  const [leveling, setLeveling] = useState<PersonRow | null>(null);
  const [removing, setRemoving] = useState<PersonRow | null>(null);
  const [adding, setAdding] = useState(false);
  const [sort, changeSort] = useSort<Column>();

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await listPeople());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não foi possível carregar as pessoas");
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca da aba ao abrir
    void load();
  }, [load]);

  if (error) return <div className="p-4"><ErrorBox message={error} onRetry={load} /></div>;
  if (!data) {
    return (
      <div className="flex justify-center p-8">
        <Spinner aria-label="Carregando" className="size-6 text-brand-cinza-escuro/70" />
      </div>
    );
  }
  const label = (id: string) => data.screens.find((screen) => screen.id === id)?.label ?? id;
  const why = (row: PersonRow) =>
    row.role === "superadmin" ? "O super admin vê tudo" : myRole === "superadmin" ? "É você" : "Só o super admin muda";

  const companiesText = (row: PersonRow) => {
    if (row.companyIds === null) return "Todas";
    const names = data.companies.filter((company) => row.companyIds?.includes(company.id)).map((company) => company.name);
    // quem vê só algumas empresas não enxerga o nome das outras
    const others = row.companyIds.length - names.length;
    if (others) names.push(`${others} ${others === 1 ? "outra" : "outras"}`);
    return names.join(", ");
  };
  const sortValue = (row: PersonRow, column: Column): string | number => {
    if (column === "name") return row.name;
    if (column === "role") return row.roleLabel;
    if (column === "screens") return row.blockedScreens.length;
    return companiesText(row);
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
        <p className="max-w-3xl text-xs text-muted-foreground">
          Tela bloqueada some do menu e não abre nem pelo endereço. O Início, a busca e o Abrir demanda ficam para todos.
          Empresa não liberada some de todas as telas, dos relatórios, das planilhas e da busca.
        </p>
        {data.canAddPeople ? (
          <Button size="sm" onClick={() => setAdding(true)}>
            Cadastrar pessoa
          </Button>
        ) : (
          <p className="text-xs text-muted-foreground">Só o super admin cadastra, remove e muda o nível das pessoas.</p>
        )}
      </div>
      <Table>
        <TableHeader>
          <TableRow>
            <SortHead label="Pessoa" column="name" sort={sort} onSort={changeSort} />
            <SortHead label="Nível" column="role" sort={sort} onSort={changeSort} />
            <SortHead label="Telas bloqueadas" column="screens" sort={sort} onSort={changeSort} />
            <SortHead label="Empresas" column="companies" sort={sort} onSort={changeSort} />
            <TableHead className={TH} />
          </TableRow>
        </TableHeader>
        <TableBody>
          {arrange(data.people, sort, sortValue).map((row) => (
            <TableRow key={row.id}>
              <TableCell className={TD}>
                <div className="font-semibold text-brand-cinza-escuro">{row.name}</div>
                <div className="text-xs text-muted-foreground">{row.email}</div>
              </TableCell>
              <TableCell className={TD}>
                <Tag color={ROLE_COLORS[row.role] ?? "cinza"}>{row.roleLabel}</Tag>
              </TableCell>
              {/* lista longa quebra a linha: não alarga a tabela nem empilha os botões (09/12) */}
              <TableCell className={`${TD} min-w-48 whitespace-normal`}>
                {row.blockedScreens.length ? row.blockedScreens.map(label).join(", ") : "Nenhuma"}
              </TableCell>
              <TableCell className={`${TD} whitespace-normal`}>{companiesText(row)}</TableCell>
              <TableCell className={`${TD} text-right`}>
                {row.canEdit ? (
                  <div className="flex justify-end gap-2">
                    {row.canChangeRole && (
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Nível de ${row.name}`}
                        onClick={() => setLeveling(row)}
                      >
                        Nível
                      </Button>
                    )}
                    <Button variant="outline" size="sm" aria-label={`Telas de ${row.name}`} onClick={() => setEditing(row)}>
                      Telas
                    </Button>
                    {row.canResetPassword && (
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Senha de ${row.name}`}
                        onClick={() => setResetting(row)}
                      >
                        Senha
                      </Button>
                    )}
                    {row.canEditCompanies && (
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Empresas de ${row.name}`}
                        onClick={() => setChoosing(row)}
                      >
                        Empresas
                      </Button>
                    )}
                    {row.canRemove && (
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Remover ${row.name}`}
                        onClick={() => setRemoving(row)}
                      >
                        Remover
                      </Button>
                    )}
                  </div>
                ) : (
                  <span className="inline-block max-w-40 text-xs whitespace-normal text-muted-foreground">{why(row)}</span>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {choosing && (
        <CompaniesDialog
          person={choosing}
          companies={data.companies}
          onClose={() => setChoosing(null)}
          onDone={async () => {
            setChoosing(null);
            await load();
          }}
        />
      )}
      {resetting && <PasswordDialog person={resetting} onClose={() => setResetting(null)} />}
      {adding && (
        <AddPersonDialog
          onClose={() => setAdding(false)}
          onDone={async () => {
            setAdding(false);
            await load();
          }}
        />
      )}
      {leveling && (
        <RoleDialog
          person={leveling}
          onClose={() => setLeveling(null)}
          onDone={async () => {
            setLeveling(null);
            await load();
          }}
        />
      )}
      {removing && (
        <RemoveDialog
          person={removing}
          onClose={() => setRemoving(null)}
          onDone={async () => {
            setRemoving(null);
            await load();
          }}
        />
      )}
      {editing && (
        <ScreensDialog
          person={editing}
          screens={data.screens}
          onClose={() => setEditing(null)}
          onDone={async () => {
            setEditing(null);
            await load();
          }}
        />
      )}
    </>
  );
}

function ScreensDialog({
  person,
  screens,
  onClose,
  onDone,
}: {
  person: PersonRow;
  screens: PeopleList["screens"];
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { error, submitting, run } = useFormAction();
  const [blocked, setBlocked] = useState<string[]>(person.blockedScreens);
  const toggle = (id: string, allowed: boolean) =>
    setBlocked((current) => (allowed ? current.filter((item) => item !== id) : [...current, id]));

  async function save() {
    await run(async () => {
      await setPersonScreens(person.id, blocked);
      toast.success("Telas salvas. Já vale para a pessoa; o menu dela muda quando ela recarregar a página.");
      await onDone();
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Telas de {person.name}</DialogTitle>
          <DialogDescription>Marque as telas que a pessoa pode usar. A desmarcada some do menu dela.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-2.5 py-2">
          {screens.map((screen) => (
            <div key={screen.id} className="flex items-center gap-2.5">
              <Checkbox
                id={`tela-${screen.id}`}
                checked={!blocked.includes(screen.id)}
                onCheckedChange={(checked) => toggle(screen.id, checked === true)}
              />
              <Label htmlFor={`tela-${screen.id}`} className="font-normal">
                {screen.label}
              </Label>
            </div>
          ))}
        </div>
        <FormError message={error} />
        <DialogFooter>
          <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
            Cancelar
          </Button>
          <Button type="button" disabled={submitting} onClick={() => void save()}>
            {submitting ? "Salvando…" : "Salvar telas"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** As empresas que a pessoa vê (Bruno, 27/11/2026): todas, ou só as marcadas. */
function CompaniesDialog({
  person,
  companies,
  onClose,
  onDone,
}: {
  person: PersonRow;
  companies: PeopleList["companies"];
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { error, submitting, run } = useFormAction();
  const [some, setSome] = useState(person.companyIds !== null);
  const [chosen, setChosen] = useState<number[]>(person.companyIds ?? []);
  const toggle = (id: number, on: boolean) =>
    setChosen((current) => (on ? [...current, id] : current.filter((item) => item !== id)));

  async function save() {
    await run(async () => {
      await setPersonCompanies(person.id, some ? chosen : null);
      toast.success("Empresas salvas. Já vale para a pessoa; a tela dela muda quando ela recarregar a página.");
      await onDone();
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Empresas de {person.name}</DialogTitle>
          <DialogDescription>
            A empresa não liberada some de todas as telas, dos relatórios, das planilhas e da busca da pessoa.
          </DialogDescription>
        </DialogHeader>
        <RadioGroup value={some ? "some" : "all"} onValueChange={(value) => setSome(value === "some")} className="py-2">
          <div className="flex items-center gap-2.5">
            <RadioGroupItem value="all" id="empresas-todas" />
            <Label htmlFor="empresas-todas" className="font-normal">
              Todas as empresas (também as cadastradas depois)
            </Label>
          </div>
          <div className="flex items-center gap-2.5">
            <RadioGroupItem value="some" id="empresas-algumas" />
            <Label htmlFor="empresas-algumas" className="font-normal">
              Só algumas
            </Label>
          </div>
        </RadioGroup>
        {some && (
          <div className="flex flex-col gap-2.5 border-t border-border/60 py-2 pl-6">
            {companies.map((company) => (
              <div key={company.id} className="flex items-center gap-2.5">
                <Checkbox
                  id={`empresa-${company.id}`}
                  checked={chosen.includes(company.id)}
                  onCheckedChange={(checked) => toggle(company.id, checked === true)}
                />
                <Label htmlFor={`empresa-${company.id}`} className="font-normal">
                  {company.name}
                </Label>
              </div>
            ))}
          </div>
        )}
        <FormError message={error} />
        <DialogFooter>
          <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
            Cancelar
          </Button>
          <Button type="button" disabled={submitting || (some && !chosen.length)} onClick={() => void save()}>
            {submitting ? "Salvando…" : "Salvar empresas"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Redefinir a senha de quem esqueceu (06/12/2026, decisão do Bruno): o sistema gera uma senha provisória, mostrada uma
 * vez só, que o admin passa à pessoa em mãos ou por telefone. No próximo login ela cria a dela; o autenticador
 * continua. Pede sempre o código do autenticador de quem redefine (revisão de 07/12: sem autenticador, não redefine).
 */
function PasswordDialog({ person, onClose }: { person: PersonRow; onClose: () => void }) {
  const { user } = useAuth();
  const { error, submitting, run } = useFormAction();
  const [code, setCode] = useState("");
  const [temporary, setTemporary] = useState<string | null>(null);
  const canConfirm = Boolean(user?.mfaEnabled);

  function generate(event: FormEvent) {
    event.preventDefault();
    run(async () => {
      try {
        setTemporary((await resetPersonPassword(person.id, code.trim())).temporaryPassword);
      } catch (err) {
        setCode("");
        throw err;
      }
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && !temporary && onClose()}>
      <DialogContent className="sm:max-w-[480px]" {...keepOpen(Boolean(temporary))}>
        <DialogHeader>
          <DialogTitle>Senha de {person.name}</DialogTitle>
          <DialogDescription>
            {temporary
              ? "Esta é a senha provisória. Ela só aparece agora."
              : "O sistema gera uma senha provisória para a pessoa entrar e criar a dela."}
          </DialogDescription>
        </DialogHeader>
        {temporary ? (
          <div className="grid gap-3">
            <Input readOnly value={temporary} aria-label="Senha provisória" className="font-mono text-lg" />
            <p className="text-sm text-muted-foreground">
              Passe a senha em mãos ou por telefone, nunca por e-mail ou chat. No próximo login, a pessoa cria uma
              senha só dela e depois usa o autenticador (ou cadastra um, se ainda não tiver).
            </p>
          </div>
        ) : (
          <form id="senha-provisoria" onSubmit={generate} className="grid gap-3">
            <p className="text-sm text-muted-foreground">
              A senha atual de {person.name} deixa de valer na hora, e as sessões abertas dela são encerradas. O
              autenticador e os computadores liberados continuam.
            </p>
            <CodeField id="senha-code" value={code} onChange={setCode} canConfirm={canConfirm} />
            <FormError message={error} />
          </form>
        )}
        <DialogFooter>
          {temporary ? (
            <>
              <Button variant="outline" onClick={() => void copyTemporary(temporary)}>
                Copiar senha
              </Button>
              <Button onClick={onClose}>Fechar</Button>
            </>
          ) : (
            <>
              <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
                Cancelar
              </Button>
              <Button type="submit" form="senha-provisoria" disabled={submitting || !code.trim()}>
                {submitting ? "Gerando…" : "Gerar senha provisória"}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Com a senha provisória na tela, a janela só fecha pelo botão Fechar: Esc ou um clique fora a perderiam. */
function keepOpen(locked: boolean) {
  if (!locked) return {};
  const stay = (event: Event) => event.preventDefault();
  return { showCloseButton: false, onEscapeKeyDown: stay, onInteractOutside: stay };
}

async function copyTemporary(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    toast.success("Senha provisória copiada.");
  } catch {
    toast.error("Não foi possível copiar: selecione a senha e copie.");
  }
}

/** Usuário ou Admin, com o que cada nível faz. */
function RoleChoice({ id, value, onChange }: { id: string; value: ScreenRole; onChange: (role: ScreenRole) => void }) {
  return (
    <div className="grid gap-2">
      <span id={`${id}-titulo`} className="text-[13px] font-semibold">
        Nível *
      </span>
      <RadioGroup
        aria-labelledby={`${id}-titulo`}
        value={value}
        onValueChange={(next) => onChange(next as ScreenRole)}
        className="gap-3"
      >
        {ROLE_CHOICES.map((choice) => (
          <div key={choice.value} className="flex items-start gap-2.5">
            <RadioGroupItem value={choice.value} id={`${id}-${choice.value}`} className="mt-0.5" />
            <Label htmlFor={`${id}-${choice.value}`} className="grid gap-0.5 font-normal">
              <span className="font-semibold text-brand-cinza-escuro">{choice.label}</span>
              <span className="text-xs text-muted-foreground">{choice.hint}</span>
            </Label>
          </div>
        ))}
      </RadioGroup>
    </div>
  );
}

/**
 * O código do autenticador de quem redefine a senha, cadastra, muda o nível ou remove. Sempre pedido (revisão de 07/12): quem
 * entrou sem autenticador vê o porquê, e o botão fica desligado.
 */
function CodeField({
  id,
  value,
  onChange,
  canConfirm,
}: {
  id: string;
  value: string;
  onChange: (code: string) => void;
  canConfirm: boolean;
}) {
  if (!canConfirm) {
    return (
      <Alert>
        <AlertDescription>Para isso, cadastre o autenticador: ele pede o código de novo a cada vez.</AlertDescription>
      </Alert>
    );
  }
  return (
    <Field label="Seu código do autenticador *" id={id} hint="Para confirmar que é você. Cada código vale uma vez.">
      <Input
        id={id}
        inputMode="numeric"
        autoComplete="one-time-code"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </Field>
  );
}

/**
 * Cadastrar pessoa (07/12/2026, pedido do Bruno: só o super admin). O sistema gera uma senha provisória, mostrada uma
 * vez só, que o super admin passa à pessoa; no primeiro login ela cria a dela e cadastra o autenticador.
 */
function AddPersonDialog({ onClose, onDone }: { onClose: () => void; onDone: () => Promise<void> }) {
  const { user } = useAuth();
  const { error, submitting, run } = useFormAction();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<ScreenRole>("financeiro");
  const [code, setCode] = useState("");
  const [created, setCreated] = useState<{ name: string; temporaryPassword: string } | null>(null);
  const canConfirm = Boolean(user?.mfaEnabled);

  function save(event: FormEvent) {
    event.preventDefault();
    run(async () => {
      try {
        const answer = await addPerson({ name: name.trim(), email: email.trim(), role, code: code.trim() });
        setCreated({ name: answer.person.name, temporaryPassword: answer.temporaryPassword });
      } finally {
        // o código vale uma vez: um código errado, ou um já usado, pede o próximo
        setCode("");
      }
    });
  }

  const close = () => (created ? void onDone() : onClose());

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && !created && close()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[520px]" {...keepOpen(Boolean(created))}>
        <DialogHeader>
          <DialogTitle>Cadastrar pessoa</DialogTitle>
          <DialogDescription>
            {created
              ? `Cadastro feito: ${created.name}. Esta é a senha provisória, que só aparece agora.`
              : "O sistema gera uma senha provisória para a pessoa entrar pela primeira vez e criar a dela."}
          </DialogDescription>
        </DialogHeader>
        {created ? (
          <div className="grid gap-3">
            <Input readOnly value={created.temporaryPassword} aria-label="Senha provisória" className="font-mono text-lg" />
            <p className="text-sm text-muted-foreground">
              Passe a senha em mãos ou por telefone, nunca por e-mail ou chat. No primeiro login, a pessoa cria uma
              senha só dela e cadastra o autenticador no celular. Se ela não deve ver todas as telas ou empresas,
              ajuste em Telas e Empresas antes de passar a senha.
            </p>
          </div>
        ) : (
          <form id="cadastrar-pessoa" onSubmit={save} className="grid gap-4">
            <Field label="Nome *" id="pessoa-nome">
              <Input
                id="pessoa-nome"
                maxLength={120}
                autoComplete="off"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </Field>
            <Field label="E-mail *" id="pessoa-email" hint="É com ele que a pessoa entra.">
              <Input
                id="pessoa-email"
                type="email"
                maxLength={254}
                autoComplete="off"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </Field>
            <RoleChoice id="pessoa-nivel" value={role} onChange={setRole} />
            <CodeField id="pessoa-code" value={code} onChange={setCode} canConfirm={canConfirm} />
            <FormError message={error} />
          </form>
        )}
        <DialogFooter>
          {created ? (
            <>
              <Button variant="outline" onClick={() => void copyTemporary(created.temporaryPassword)}>
                Copiar senha
              </Button>
              <Button onClick={close}>Fechar</Button>
            </>
          ) : (
            <>
              <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
                Cancelar
              </Button>
              <Button
                type="submit"
                form="cadastrar-pessoa"
                disabled={submitting || !name.trim() || !email.trim() || !code.trim()}
              >
                {submitting ? "Cadastrando…" : "Cadastrar"}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Mudar o nível entre Usuário e Admin (07/12/2026): só o super admin, e não o próprio. */
function RoleDialog({
  person,
  onClose,
  onDone,
}: {
  person: PersonRow;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { user } = useAuth();
  const { error, submitting, run } = useFormAction();
  const current: ScreenRole = person.role === "admin" ? "admin" : "financeiro";
  const [role, setRole] = useState<ScreenRole>(current);
  const [code, setCode] = useState("");
  const canConfirm = Boolean(user?.mfaEnabled);
  const labelOf = (value: ScreenRole) => ROLE_CHOICES.find((choice) => choice.value === value)?.label ?? value;

  function save(event: FormEvent) {
    event.preventDefault();
    run(async () => {
      try {
        await setPersonRole(person.id, role, code.trim());
      } catch (err) {
        setCode("");
        throw err;
      }
      toast.success("Nível salvo. Já vale para a pessoa; o menu dela muda quando ela recarregar a página.");
      await onDone();
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle>Nível de {person.name}</DialogTitle>
          <DialogDescription>
            Hoje: {labelOf(current)}. Vale no próximo clique da pessoa. As telas e as empresas dela continuam como estão.
          </DialogDescription>
        </DialogHeader>
        <form id="nivel-pessoa" onSubmit={save} className="grid gap-4">
          <RoleChoice id="nivel" value={role} onChange={setRole} />
          <CodeField id="nivel-code" value={code} onChange={setCode} canConfirm={canConfirm} />
          <FormError message={error} />
        </form>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
            Cancelar
          </Button>
          <Button type="submit" form="nivel-pessoa" disabled={submitting || role === current || !code.trim()}>
            {submitting ? "Salvando…" : role === current ? "Salvar nível" : `Mudar para ${labelOf(role)}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Remover (10/12/2026, pedido do Bruno): a conta fica desativada, sem apagar. A pessoa sai no próximo clique, e o nome
 * dela continua no histórico do que fez. Volta só pelo comando do servidor.
 */
function RemoveDialog({
  person,
  onClose,
  onDone,
}: {
  person: PersonRow;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { user } = useAuth();
  const { error, submitting, run } = useFormAction();
  const [code, setCode] = useState("");
  const canConfirm = Boolean(user?.mfaEnabled);

  function confirm(event: FormEvent) {
    event.preventDefault();
    run(async () => {
      try {
        await removePerson(person.id, code.trim());
        toast.success(`Conta de ${person.name} removida.`);
      } catch (err) {
        // removida em outra aba, ou a resposta se perdeu depois de remover: só atualiza a lista
        if (!(err instanceof ApiError && err.status === 404)) {
          setCode("");
          throw err;
        }
        toast.info(`A conta de ${person.name} já tinha sido removida.`);
      }
      await onDone();
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent className="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle>Remover {person.name}?</DialogTitle>
          <DialogDescription>
            {person.email} perde o acesso no próximo clique e sai desta lista. O que a pessoa fez continua no histórico,
            com o nome dela. O e-mail não serve para um cadastro novo: para desfazer, peça a quem cuida do servidor, e a
            conta volta como estava.
          </DialogDescription>
        </DialogHeader>
        <form id="remover-pessoa" onSubmit={confirm} className="grid gap-4">
          <CodeField id="remover-code" value={code} onChange={setCode} canConfirm={canConfirm} />
          <FormError message={error} />
        </form>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={submitting} onClick={onClose}>
            Cancelar
          </Button>
          <Button type="submit" form="remover-pessoa" variant="destructive" disabled={submitting || !code.trim()}>
            {submitting ? "Removendo…" : "Remover"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
