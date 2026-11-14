// Comportamentos minimos da central de ajuda (sem eval; compativel com a CSP "script-src 'self'").
(function () {
  "use strict";

  // Enter envia; Shift+Enter quebra a linha. Nao interfere na digitacao com IME (acentos compostos).
  document.addEventListener("keydown", function (e) {
    var alvo = e.target;
    if (!(alvo instanceof HTMLTextAreaElement) || !alvo.hasAttribute("data-enviar-com-enter")) return;
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      // requestSubmit() ignora o botao desabilitado, entao o bloqueio do Enviar precisa ser respeitado aqui.
      var botao = alvo.form && alvo.form.querySelector("#botao-enviar");
      if (alvo.form && alvo.value.trim() !== "" && !(botao && botao.disabled)) alvo.form.requestSubmit();
    }
  });

  // Limpa o campo assim que o envio comeca (o htmx ja leu o valor); a resposta do atendimento pode demorar.
  // Se o envio falhar (409/422/rede), devolve o texto para o cliente tentar de novo, sem sobrescrever o que ele ja digitou.
  var enviado = new WeakMap();
  document.addEventListener("htmx:beforeRequest", function (e) {
    var f = e.target;
    if (!(f instanceof HTMLFormElement) || !f.hasAttribute("data-limpar-ao-enviar")) return;
    var t = f.querySelector("textarea");
    if (!t) return;
    enviado.set(f, t.value);
    // f.reset() devolveria o texto do atalho (valor inicial do campo); por isso o campo e esvaziado de fato,
    // e o atalho vale so para a primeira mensagem.
    t.defaultValue = "";
    t.value = "";
    var atalho = f.querySelector('input[name="atalho"]');
    if (atalho) atalho.value = "";
    t.focus();
  });
  document.addEventListener("htmx:afterRequest", function (e) {
    var f = e.target;
    if (!(f instanceof HTMLFormElement) || !f.hasAttribute("data-limpar-ao-enviar") || !enviado.has(f)) return;
    var texto = enviado.get(f);
    enviado.delete(f);
    var t = f.querySelector("textarea");
    if (e.detail.xhr.status >= 300 || e.detail.xhr.status === 0) {
      if (t && t.value === "") t.value = texto;
    }
  });

  // Mantem a conversa rolada para a mensagem mais recente.
  document.addEventListener("htmx:afterSwap", function (e) {
    if (e.target && e.target.id === "conversa") e.target.scrollTop = e.target.scrollHeight;
  });
})();
