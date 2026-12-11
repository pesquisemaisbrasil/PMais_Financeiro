/**
 * "Carregando" das telas e seções que esperam o servidor (pedido do Bruno, 10/12, no modelo do vídeo
 * que ele mandou): três círculos azuis que se afastam e se juntam enquanto giram, com o texto embaixo.
 * Só aparece depois de 300 ms, para o carregamento rápido não piscar na tela. O botão que espera
 * continua com o `Spinner` pequeno.
 */
export function Loading({ label = "Carregando" }: { label?: string }) {
  return (
    <div role="status" aria-label={label} className="loading">
      <div className="loading-mark" aria-hidden="true">
        <span className="loading-arm">
          <span className="loading-dot" />
        </span>
        <span className="loading-arm">
          <span className="loading-dot" />
        </span>
        <span className="loading-arm">
          <span className="loading-dot" />
        </span>
      </div>
      <span className="loading-text" aria-hidden="true">
        Carregando
      </span>
    </div>
  );
}
