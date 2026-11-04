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

  // ---------- Aviso de "precisa de um humano" ----------
  // Qualquer pagina do operador acompanha /operador/pendentes. O aviso fica visivel enquanto houver pendencia; quando um
  // atendimento ENTRA na lista (novo), tambem toca um bipe, pisca o titulo da aba e chama a atencao do leitor de tela.
  document.addEventListener("DOMContentLoaded", function () {
    var caixa = document.getElementById("alerta-operador");
    if (!caixa) return;
    var titulo = document.getElementById("alerta-titulo"), detalhe = document.getElementById("alerta-detalhe");
    var link = document.getElementById("alerta-link"), botaoSom = document.getElementById("alerta-som");
    var tituloBase = document.title;
    var conhecidos = null;             // null ate a primeira leitura: o que ja estava pendente ao abrir a pagina nao apita
    var dispensados = {};              // protocolos que o operador dispensou (voltam a avisar se sairem e entrarem de novo)
    var som = lerSom();
    var audio = null, pisca = null, atualizando = false, pendenteDeNovo = false;

    function lerSom() { try { return localStorage.getItem("op-alerta-som") !== "off"; } catch (_e) { return true; } }
    function gravarSom() { try { localStorage.setItem("op-alerta-som", som ? "on" : "off"); } catch (_e) { /* sem storage: so nao lembra */ } }
    function mostrarSom() {
      botaoSom.textContent = som ? "Som: ligado" : "Som: desligado";
      botaoSom.setAttribute("aria-pressed", som ? "true" : "false");
    }

    function bipe() {
      if (!som) return;
      try {
        audio = audio || new (window.AudioContext || window.webkitAudioContext)();
        if (audio.state === "suspended") audio.resume();      // o navegador so libera o som depois de um clique na pagina
        [880, 1175].forEach(function (freq, i) {
          var osc = audio.createOscillator(), ganho = audio.createGain(), t0 = audio.currentTime + i * 0.18;
          osc.frequency.value = freq;
          ganho.gain.setValueAtTime(0.0001, t0);
          ganho.gain.exponentialRampToValueAtTime(0.2, t0 + 0.02);
          ganho.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.16);
          osc.connect(ganho); ganho.connect(audio.destination);
          osc.start(t0); osc.stop(t0 + 0.17);
        });
      } catch (_e) { /* sem audio: o aviso visual continua */ }
    }

    function piscarTitulo(total) {
      if (pisca) clearInterval(pisca);
      var ligado = false;
      pisca = setInterval(function () {
        ligado = !ligado;
        document.title = ligado ? "⚠ Atender (" + total + ")" : "(" + total + ") " + tituloBase;
        if (!document.hidden && ligado === false) { clearInterval(pisca); pisca = null; }   // parou de piscar ao olhar a aba
      }, 900);
    }

    function atualizarVisao(itens, novos) {
      var total = itens.length;
      document.title = total ? "(" + total + ") " + tituloBase : tituloBase;
      novos.forEach(function (i) { delete dispensados[i.id]; });
      if (!itens.some(function (i) { return !dispensados[i.id]; })) { caixa.hidden = true; return; }
      var primeiro = novos[0] || itens[0];
      titulo.textContent = total === 1 ? "1 atendimento precisa de um operador." : total + " atendimentos precisam de um operador.";
      detalhe.textContent = primeiro.id + " · " + primeiro.cliente + (primeiro.pedido ? " · " + primeiro.pedido : "");
      link.href = total === 1 ? "/operador/atendimentos/" + encodeURIComponent(primeiro.id) : "/operador?pendentes=1";
      link.textContent = total === 1 ? "Atender agora" : "Ver pendentes";
      caixa.hidden = false;
      if (novos.length) {
        caixa.classList.remove("alerta-novo"); void caixa.offsetWidth; caixa.classList.add("alerta-novo");
        bipe();
        if (document.hidden) piscarTitulo(total);
      }
    }

    function atualizar() {
      if (atualizando) { pendenteDeNovo = true; return; }
      atualizando = true;
      fetch("/operador/pendentes", { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (dados) {
          if (!dados) return;
          // quem esta com a tela do proprio atendimento aberta ja esta atendendo: nao entra no aviso
          var aberto = (location.pathname.match(/^\/operador\/atendimentos\/([^/]+)/) || [])[1];
          var itens = dados.itens.filter(function (i) { return !aberto || i.id !== decodeURIComponent(aberto); });
          var novos = conhecidos ? itens.filter(function (i) { return !conhecidos[i.id]; }) : [];
          conhecidos = {};
          itens.forEach(function (i) { conhecidos[i.id] = true; });
          atualizarVisao(itens, novos);
        })
        .catch(function () { /* rede instavel: tenta de novo no proximo evento ou no ciclo de 30 s */ })
        .then(function () {
          atualizando = false;
          if (pendenteDeNovo) { pendenteDeNovo = false; atualizar(); }
        });
    }

    var espera = null;
    function agendar() { clearTimeout(espera); espera = setTimeout(atualizar, 400); }

    botaoSom.addEventListener("click", function () { som = !som; gravarSom(); mostrarSom(); if (som) bipe(); });
    document.getElementById("alerta-fechar").addEventListener("click", function () {
      Object.keys(conhecidos || {}).forEach(function (id) { dispensados[id] = true; });
      caixa.hidden = true;
    });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) return;
      if (pisca) { clearInterval(pisca); pisca = null; }
      atualizar();
    });

    mostrarSom();
    atualizar();
    setInterval(atualizar, 30000);                             // rede de seguranca caso o SSE caia
    if (window.EventSource) {
      var fonte = new EventSource("/operador/eventos");        // reconecta sozinho
      ["status", "proposta", "mensagem"].forEach(function (tipo) { fonte.addEventListener(tipo, agendar); });
    }
  });
})();
