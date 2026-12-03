"use client";

import { SearchSelect } from "@/components/SearchSelect";
import { ORIGIN_FILTERS } from "@/lib/connect";

/** Filtro "Origem" dos projetos: do P+ Connect ou cadastrados no Financeiro (Cadastros e Relatório do projeto, 02/12). */
export function OriginFilter({
  id,
  value,
  onChange,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="flex w-full max-w-[320px] items-center gap-2">
      <span className="shrink-0 text-xs font-semibold text-brand-cinza-escuro">Origem</span>
      <SearchSelect
        id={id}
        ariaLabel={`Origem: ${ORIGIN_FILTERS.find((option) => option.id === value)?.label ?? "Todas as origens"}`}
        // o botão não encolhe por padrão: com o rótulo ao lado, passava da borda do quadro (02/12)
        className="min-w-0 shrink"
        value={value}
        onChange={(next) => onChange(next || "todas")}
        options={[...ORIGIN_FILTERS]}
      />
    </div>
  );
}
