/**
 * "Carregando" das telas e seções que esperam o servidor (pedido do Bruno, 10/12): três círculos
 * azuis que respiram e giram, com o texto embaixo. Só aparece depois de 300 ms, para o carregamento
 * rápido não piscar na tela. O botão que espera continua com o `Spinner` pequeno.
 */
export function Loading({ label = "Carregando" }: { label?: string }) {
  return (
    <div role="status" aria-label={label} className="loading">
      <div className="loading-mark" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
      <span className="loading-text" aria-hidden="true">
        Carregando
      </span>
    </div>
  );
}
