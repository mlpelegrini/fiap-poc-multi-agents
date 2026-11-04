// Comportamentos minimos da central de ajuda (sem eval; compativel com a CSP "script-src 'self'").
(function () {
  "use strict";

  // Enter envia; Shift+Enter quebra a linha. Nao interfere na digitacao com IME (acentos compostos).
  document.addEventListener("keydown", function (e) {
    var alvo = e.target;
    if (!(alvo instanceof HTMLTextAreaElement) || !alvo.hasAttribute("data-enviar-com-enter")) return;
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      if (alvo.form && alvo.value.trim() !== "") alvo.form.requestSubmit();
    }
  });

  // Depois de um envio bem-sucedido, limpa o campo; em erro (409/422) o texto fica para o cliente tentar de novo.
  document.addEventListener("htmx:afterRequest", function (e) {
    var f = e.target;
    if (f instanceof HTMLFormElement && f.hasAttribute("data-limpar-ao-enviar") && e.detail.xhr.status < 300) {
      f.reset();
      var t = f.querySelector("textarea");
      if (t) t.focus();
    }
  });

  // Mantem a conversa rolada para a mensagem mais recente.
  document.addEventListener("htmx:afterSwap", function (e) {
    if (e.target && e.target.id === "conversa") e.target.scrollTop = e.target.scrollHeight;
  });
})();
