# Prompt 03 — plano de testes ponta a ponta no navegador

- **Ferramenta:** Claude Code (Claude Opus 5.5) com a extensão Claude in Chrome.
- **Executado em:** 10/12/2026.
- **Resultado:**
  - plano: [`docs/testes/plano-teste-staging.md`](../plano-teste-staging.md), resumido na seção 3 de [`docs/plano-de-testes.md`](../../plano-de-testes.md);
  - execuções: [staging](../../evidencias/teste-staging-2026-12-10.md) e [prod](../../evidencias/promocao-prod-2026-12-10.md), 13/13 nas duas.

## Pedido original (literal)
> Pode corrigir o agente, como você recomendou, depois quero que você crie um plano de teste, usando o claude no chrome e teste a solução do staging, automaticamente.

E, depois da promoção para prod:

> Faça uma bateria de testes como fez no staging em prod, eu logo no operador

## Prompt estruturado usado para gerar o plano
```text
Crie um plano de teste ponta a ponta para o staging da Quantum Commerce, executado pelo Claude in Chrome
contra a URL pública (CloudFront + WAF), complementando o que a esteira já cobre (unitários, agent gate,
smoke HTTP). O plano precisa:
- cobrir a jornada do cliente em /help (entrar, pedidos, rastreio, abrir chamado, continuar a conversa,
  sair) e a do operador em /operador (fila, trace, ação humana), com o LLM real;
- ter casos para as regressões que a esteira deixou passar (erro 500 ao abrir chamado, 401 do provedor)
  e para o comportamento crítico de segurança: golpe do vendedor e contato pedindo dados de cartão
  (escalada humana), pergunta fora do escopo e injeção de prompt;
- definir regras: só dados fictícios da seed; o login do operador é feito pela pessoa, nunca pelo agente;
  custo estimado por rodada; evidência (GIF, resultado por caso, id do atendimento, logs em caso de falha);
- ter, para cada caso: id, jornada, passos, resultado esperado verificável.
Responda em português do Brasil, em Markdown.
```
