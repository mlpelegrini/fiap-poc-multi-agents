# Roteiro do pitch (5 minutos)

Roteiro da apresentação da fase 3, slide a slide. O mesmo texto está nas notas de cada slide. Os tempos somam
cerca de 5 minutos.

| # | Slide | Tempo | Fala |
|---|---|---|---|
| 1 | Do PR ao cliente, com prova | 20 s | Nas fases anteriores construímos um atendimento multiagente com RAG para a Quantum Commerce. Nesta fase, o trabalho foi levar esse sistema para produção na AWS, com uma esteira que prova, a cada mudança, que o atendimento não piorou. |
| 2 | O desafio | 25 s | O risco do cenário é um erro de atendimento chegar a um cliente real. Então a regra da esteira é: nada muda em produção sem evidência. E a evidência precisa ser por categoria, porque uma melhora na média pode esconder uma piora numa classe específica, como golpe do vendedor. |
| 3 | Arquitetura na AWS | 25 s | Staging e prod são dois stacks Terraform separados, cada um com a sua VPC. O cliente entra pelo CloudFront com WAF; o load balancer é interno e só aceita o CloudFront; a aplicação roda no Fargate, em subnet privada, e grava no Postgres. Nenhum segredo fica no repositório: a esteira autentica por OIDC, e as chaves vivem no Secrets Manager. |
| 4 | A esteira | 30 s | Todo PR passa pelo CI e pelo agent gate. No merge, a esteira gera uma única imagem, identificada pelo SHA do commit. Ela vai sozinha para staging, com canário e smoke na URL pública. Para prod, uma pessoa aprova no GitHub Environment, e o que sobe é o mesmo digest que passou por staging, sem rebuild. |
| 5 | A esteira em números | 20 s | Os números vêm da API do GitHub Actions, por um script versionado. O CI no PR leva menos de 4 minutos no p95, e do merge até staging são 20 minutos, com canário. A taxa de falha de deploy está fora do SLO, e deixamos isso visível. |
| 6 | Agent gate | 35 s | O gate avalia com o mesmo provedor de produção, porque os limiares foram calibrados para ele. No PR roda uma amostra estratificada barata; no merge, a base completa, que vira a baseline. A regra: se qualquer categoria cai abaixo do piso ou além da tolerância, reprova, mesmo que a média geral melhore. Nos adversariais, o piso é 100%. |
| 7 | Regressão barrada | 25 s | Para provar que o gate funciona, abrimos um PR real com uma piora de propósito: o agente passa a escalar menos para humano. O gate mede a queda, reprova, e a branch protection impede o merge. O PR número 2 está aberto como evidência. |
| 8 | GitOps | 30 s | Tudo que muda o comportamento do agente fica declarado por ambiente: modelo, versão dos prompts, decodificação e limiares. A versão dos prompts é um hash dos arquivos, e o Terraform se recusa a aplicar se o código não bate com o declarado. Promover para prod é abrir um PR que altera o arquivo de prod. |
| 9 | Rollout | 30 s | Em prod, a versão nova recebe 10% do tráfego por três minutos. Se aparecerem erros 5xx ou tasks não saudáveis, o ECS volta sozinho para a versão anterior. A evolução que propomos usa o operador humano que já existe: as respostas da versão canário passariam por revisão antes de chegar ao cliente. |
| 10 | Book de métricas | 30 s | O book tem três grupos. Na esteira e no serviço, os SLOs viraram alarmes e um painel no CloudWatch. Dois indicadores estão fora e aparecem como estão: a taxa de falha de deploy e a disponibilidade, que teve dois 5xx na troca de tasks de um deploy. Na qualidade, além do acerto, medimos o "não sei" quando a política tinha a resposta. |
| 11 | Testes | 25 s | O plano de testes foi gerado com IA, e os prompts estão no repositório. São camadas que se completam: unitários e contratos em todo PR, o gate para a qualidade e o teste ponta a ponta no navegador, que achou dois problemas que nenhum teste automático pegou. |
| 12 | Custo | 15 s | O custo é controlado: um teto no AWS Budgets com alertas, ambientes que só ficam ligados quando precisam, e o custo de LLM medido por PR e por atendimento. |
| 13 | Links | 15 s | Todos os links estão aqui e no README do repositório: o código, o agente no ar, a esteira promovendo para prod, o gate reprovando e os prompts do plano de testes. Obrigado. |

**Vídeo:** [a incluir: link do vídeo].
