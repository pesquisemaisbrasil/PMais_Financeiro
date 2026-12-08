"use client";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PAGE_SIZES, asPageSize, pageSizeLabel, type PageSize } from "@/lib/page-size";

/** Quantas contas a página mostra: 12, 50, 100 ou todas (reunião de 04/12/2026), no alto da lista. */
export function PageSizePicker({
  value,
  onChange,
  noun = "Contas",
  all = "Todas",
}: {
  value: PageSize;
  onChange: (size: PageSize) => void;
  noun?: string;
  /** O nome de "todas" ("Todos" para títulos). */
  all?: string;
}) {
  return (
    <Select value={String(value)} onValueChange={(next) => onChange(asPageSize(next))}>
      <SelectTrigger className="w-[150px] bg-card" aria-label={`${noun} por página`}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {PAGE_SIZES.map((size) => (
          <SelectItem key={size} value={String(size)}>
            {pageSizeLabel(size, all)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
