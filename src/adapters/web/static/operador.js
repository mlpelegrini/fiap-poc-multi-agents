// Painel do operador (sem eval; compativel com a CSP "script-src 'self' unpkg jsdelivr").
(function () {
  "use strict";

  var abertos = [];

  function avisarFalhaDoDiagrama(texto) {
    var aviso = document.getElementById("aviso-diagrama");
    if (aviso) { if (texto) aviso.textContent = texto; aviso.hidden = false; }
    var fonte = document.getElementById("diagrama-fonte");
    if (fonte) fonte.open = true;
  }

  // Mermaid so existe na pagina do atendimento. Se o CDN estiver bloqueado, mostra o codigo do diagrama como texto.
  function renderizarDiagramas() {
    var nos = document.querySelectorAll("pre.mermaid:not([data-processed])");
    if (!nos.length) return;
    if (!window.mermaid) { avisarFalhaDoDiagrama(); return; }
    window.mermaid.run({ nodes: nos }).catch(function () {
      avisarFalhaDoDiagrama("O diagrama não pôde ser desenhado. O código está logo abaixo.");
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (window.mermaid) {
      // "strict": o Mermaid saneia o texto dos rotulos e desliga HTML/cliques dentro do diagrama.
      window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "neutral", sequence: { useMaxWidth: false } });
    }
    renderizarDiagramas();
  });

  // O painel se atualiza por SSE; preserva o que o operador abriu/digitou e redesenha o diagrama.
  // Rascunhos so sobrevivem a atualizacoes automaticas (GET): apos enviar uma acao (POST) os campos recomecam limpos.
  var rascunhos = {};
  var foco = null;
  document.addEventListener("htmx:beforeSwap", function (e) {
    if (!e.detail.target || e.detail.target.id !== "painel") return;
    var envio = e.detail.requestConfig && e.detail.requestConfig.verb === "post";
    abertos = Array.prototype.map.call(e.detail.target.querySelectorAll("details[open][data-id]"), function (d) {
      return d.getAttribute("data-id");
    });
    rascunhos = {};
    foco = null;
    if (envio) return;
    Array.prototype.forEach.call(e.detail.target.querySelectorAll("[data-rascunho]"), function (c) {
      if (c.id && c.value !== c.defaultValue) rascunhos[c.id] = c.value;
    });
    if (document.activeElement && document.activeElement.id && document.activeElement.hasAttribute("data-rascunho")) {
      foco = document.activeElement.id;
    }
  });
  document.addEventListener("htmx:afterSwap", function (e) {
    if (!e.detail.target || e.detail.target.id !== "painel") return;
    abertos.forEach(function (id) {
      var d = e.detail.target.querySelector('details[data-id="' + id.replace(/"/g, "") + '"]');
      if (d) d.open = true;
    });
    Object.keys(rascunhos).forEach(function (id) {
      var c = document.getElementById(id);
      if (c) c.value = rascunhos[id];
    });
    if (foco) {
      var f = document.getElementById(foco);
      if (f) f.focus();
    }
    renderizarDiagramas();
  });
})();
