# Registro de decisões — Fase 3

Decisões tomadas pelo responsável pelo projeto, em ordem cronológica. As de arquitetura têm um ADR (`docs/adr/`), que traz as opções e as consequências. Este registro é a fonte do deck de entrega (etapa 7) e é atualizado a cada PR.

| Data | Decisão | Motivo | Onde está |
|---|---|---|---|
| 08/12/2026 | Evoluir o `fiap-amai` com a estrutura do template, em vez de recomeçar pelo template | Mantém o histórico e os ~900 testes das fases 1 e 2 | ADR 001 |
| 08/12/2026 | Conta AWS única, com staging e prod isolados em duas VPCs e dois estados | Um responsável, prazo curto; Organizations fica como evolução | ADR 002 |
| 08/12/2026 | Teto de US$ 100/mês com Budget e alertas por e-mail; NAT Gateway mantido (um por VPC) | Custo previsível; rede privada no padrão | Plano §8.1, `infra/bootstrap/orcamento.tf` |
| 08/12/2026 | Anthropic + Voyage no agent gate e em produção; Ollama só no smoke | O gate mede o sistema calibrado, com o mesmo provedor de produção | ADR 009 (proposto), `docs/agent-gate.md` |
| 08/12/2026 | GitOps sincronizado para o SSM Parameter Store | Mais simples e barato que o AppConfig | ADR 008 (etapa 5) |
| 08/12/2026 | Mudanças no núcleo do agente só com aprovação, decididas na etapa 5 | Proteger o comportamento medido nas fases 1 e 2 | Plano §10 |
| 09/12/2026 | Alvo do deploy: AWS própria; LocalStack só como plano B | Avaliação pede ambiente real; LocalStack cobre o risco | Plano §10.8 |
| 09/12/2026 | Agent gate autenticado na Anthropic por Workload Identity Federation (OIDC do GitHub), sem chave | Nenhum segredo de longa duração no GitHub | `.github/workflows/agent-gate.yml` |
| 09/12/2026 | Regra da federação casa pelos claims `repository`/`repository_owner`, não por `event_name` nem `sub` | O `sub` do repositório é o imutável (com IDs); `event_name = push` barrava os PRs | `docs/agent-gate.md` |
| 09/12/2026 | Correções no núcleo aprovadas: regras citadas restritas por enum aos trechos recuperados; estado por chamado sem compartilhar a instância (condição de corrida) | Eram as causas dos ERROs do gate | `src/application/area_agent.py` |
| 09/12/2026 | Gate em dois modos: amostra estratificada no PR (51 casos) e base completa (216) no merge, com limites próprios por modo | Custo e tempo no PR; rigor na `main` | `agente/limites.yaml`, `docs/agent-gate.md` |
| 09/12/2026 | PR #6 (regressão proposital) fica aberto como evidência e nunca recebe merge | Prova de que o gate bloqueia | PR #6 |
| 09/12/2026 | Branch protection por *ruleset* na `main`: PR obrigatório, 4 checks obrigatórios, branch atualizada, sem *force push* | O gate só vale se for obrigatório | GitHub → Settings → Rules |
| 09/12/2026 | Contrato `atender()` exposto por `POST /api/atender` com token Bearer; front em Streamlit; smoke com Ollama e modelos pequenos | Contrato pedido pela fase; o smoke cabe no CI sem chave | `src/adapters/atender.py`, `front/app.py` |
| 09/12/2026 | Acesso da esteira à AWS por OIDC, uma role por GitHub Environment | Nenhuma chave da AWS no GitHub; prod protegido pela aprovação | ADR 013 |
| 09/12/2026 | **Nenhuma permissão do IAM com curinga: toda action por extenso**; `Resource "*"` só onde a API da AWS não aceita restrição por recurso | Menor privilégio verificável; regra do responsável | ADR 013, `infra/verificar_politicas.py` |
| 09/12/2026 | **Ambientes efêmeros**: criados sob demanda e destruídos todo dia às 23h (Brasília); `MANTER_LIGADO_ATE` suspende | É um experimento; ligado o tempo todo custaria ≈ US$ 100/mês por ambiente | ADR 014 |
| 09/12/2026 | ECR e segredo da aplicação ficam no bootstrap (sobrevivem ao destroy) | Mesma imagem promovida entre ambientes; o segredo é gravado por um humano | ADR 014, `infra/bootstrap/persistentes.tf` |
| 09/12/2026 | Deck de entrega em PPTX (exportável para PDF), montado na etapa 7 a partir deste registro, dos ADRs, do inventário e das evidências | O enunciado aceita PDF ou PPT | Plano §7, etapa 7 |
| 09/12/2026 | **Repositório público `mlpelegrini/fiap-poc-multi-agents`**, recriado a partir do privado com o histórico filtrado (`git filter-repo`): saem o material de aula, os prompts de trabalho, configurações locais de ferramentas e traces de execuções locais; e-mails pessoais trocados pelos *noreply* do GitHub. O `fiap-amai` continua privado, com o mesmo nome, e fica arquivado (PRs #1–#8, inclusive a evidência original do gate) | Aprovação manual nativa do GitHub Environment só existe em repositório público nos planos Free/Pro/Team; o corretor precisa de acesso | Este registro; `.gitignore` |
| 09/12/2026 | `data/chamados-200.csv` e `data/central-documentos/` (fornecidos pela FIAP) e os arquivos do template do professor (`aie-devops-labs`, público) permanecem, com a origem citada | O sistema depende da base; o enunciado exige o CSV inalterado | ADR 001 |
| 09/12/2026 | **Trunk-based com promoção por aprovação**: uma branch (`main`), imagem única por digest, staging automático, prod com aprovação no Environment (no lugar de uma branch por ambiente) | Mesmo artefato em todos os ambientes, gate uma vez por mudança, sem divergência de branches | ADR 015, `.github/workflows/cd.yml` |
| 09/12/2026 | ALB **interno**, publicado pelo CloudFront por VPC origin, com WAF; sem domínio próprio (certificado `*.cloudfront.net`) | ALB sem exposição à internet e sem HTTP aberto entre a CDN e a origem | ADR 003 |
| 09/12/2026 | Senha do RDS gerada e guardada pelo próprio RDS (`manage_master_user_password`) | A senha nunca passa pelo Terraform, pelo estado ou pelo GitHub | `infra/ambientes/banco.tf` |
| 09/12/2026 | Segredo da aplicação gravado por `python -m infra.gravar_segredo <amb>` a partir do `.env` local; tokens de sessão e da API gerados se faltarem | Nenhum valor no chat, na tela ou na linha de comando | `infra/gravar_segredo.py` |
| 10/12/2026 | Base completa do gate no push só quando o agente muda; `cd.yml` ignora mudanças só de bootstrap, testes ou documentação | Uma mudança de infraestrutura pagou uma avaliação completa e reprovou por ruído; o merge do bootstrap disparou um deploy antes de o bootstrap ser reaplicado | `agent-gate.yml`, `cd.yml`, `docs/agent-gate.md` |
| 10/12/2026 | Pendente: investigar o `ERRO` intermitente do compositor (R00083, R00143) | Aparece em ~1% dos casos e pesa no piso por categoria | `docs/agent-gate.md` |
