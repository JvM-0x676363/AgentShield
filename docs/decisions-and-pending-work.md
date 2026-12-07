# Decisões e pendências de segurança para agentes de IA

> Registro de continuidade — 28 de novembro de 2026.
>
> Este documento contém decisões de arquitetura e pendências do projeto. Não
> inclua segredos, credenciais, tokens, chaves privadas, saídas de comandos
> sensíveis ou detalhes de ambientes pessoais.

## Objetivo

Manter uma base de segurança reutilizável para desenvolvimento assistido por
IA. A política deve bloquear riscos reais, solicitar confirmação para ações de
risco moderado ou com efeito externo e preservar a produtividade em atividades
locais e previsíveis.

## Decisões confirmadas

### Estrutura em camadas

A configuração seguirá três camadas:

1. **Baseline obrigatória** — controles que não podem ser enfraquecidos por
   templates ou preferências de usuário: proteção de segredos, sandbox,
   privilégios mínimos, bloqueio de bypass, rede fechada por padrão e controle
   de ferramentas externas.
2. **Regras do repositório** — comandos e fluxos seguros, específicos do
   projeto, como testes, lint, build e scanners aprovados.
3. **Templates opcionais de integração** — MCPs e plugins selecionados
   explicitamente durante instalação ou deploy.

Nenhum template pode reduzir as restrições da baseline obrigatória.

### MCPs e plugins

Por se tratar de um projeto open source, MCPs e plugins não serão assumidos
como parte de um ambiente corporativo específico.

- Padrão: nenhum MCP e nenhum plugin habilitado.
- Templates terão allowlists explícitas, escopo mínimo e documentação de
  risco.
- Integrações com cloud, Kubernetes, bancos de dados, publicação, Git remoto
  ou mensageria devem iniciar em modo de confirmação (`ask`/`prompt`).
- Templates não podem conceder acesso a credenciais, produção ou rede sem
  restrição.
- Um template deve registrar vendor, versão mínima, fonte oficial, permissões
  solicitadas e nível de risco.

### Seleção explícita no deploy

Instaladores e deploys deverão aceitar um perfil e templates opcionais, por
exemplo:

```text
Profile: strict | balanced | developer
McpTemplate: none | code-quality | <template-futuro>
PluginTemplate: none | <template-futuro>
```

O desenho deve incluir modo de visualização (`-WhatIf`/`--dry-run`), validação
antes da gravação, backup seguro do arquivo que será substituído e falha fechada
para valores inválidos. Entradas do usuário não devem ser interpoladas como
comandos.

### Referências normativas nos arquivos

As baselines e templates receberão referências curtas no cabeçalho, não em cada
linha. O padrão pretendido é:

```text
Security baseline: least privilege, explicit approval and deny-by-default.
References: NIST SSDF SP 800-218 (PO.3, PO.5, PS.1, PW.8);
OWASP ASVS (V1, V2, V7, V14); OWASP Secure Coding with AI.
Vendor docs: <URL oficial>
Scope: baseline obrigatória; templates opcionais não podem enfraquecê-la.
```

Os templates opcionais acrescentarão nível de risco, necessidade de seleção
explícita e os limites de acesso que preservam.

### Critério para deny, ask/prompt e allow

| Categoria | Decisão padrão |
| --- | --- |
| Segredos, chaves, `.env`, certificados e credenciais cloud | bloquear |
| Bypass de sandbox, TLS, autenticação, hooks ou revisão | bloquear |
| Elevação administrativa e configuração global persistente | pedir confirmação |
| Instalação/atualização de dependências e execução de hooks | pedir confirmação |
| Rede, downloads, URLs externas e novos MCPs | pedir confirmação; usar allowlist quando possível |
| Deploy, publicação, infraestrutura, Terraform, Kubernetes e Docker | pedir confirmação |
| Git destrutivo | pedir confirmação ou bloquear, conforme irreversibilidade |
| Busca, diff, lint/test/build local conhecido e scanners aprovados | permitir, limitado ao workspace |

Regras genéricas devem ser evitadas quando anulam regras específicas. Em
particular, a precedência de regras do Antigravity é `deny` > `ask` > `allow`;
um `ask` genérico pode se sobrepor a uma permissão específica.

## Referências técnicas a manter

- NIST SSDF SP 800-218: hardening, menor privilégio, proteção de
  código/configuração e gestão de ambientes.
- OWASP ASVS: controles de arquitetura, autenticação, logging e proteção de
  dados/rede aplicáveis conforme o contexto.
- OWASP Secure Coding with AI Cheat Sheet: proveniência de ferramentas,
  proteção contra prompt injection e princípio de menor agência.
- Documentação oficial de permissões do Codex, Claude Code e Google
  Antigravity, usada para validar sintaxe e precedência antes de mudanças.

## Backlog consolidado

### Validar antes de distribuir

1. **Codex sem MCP padrão (prioridade alta):** criar um perfil de
   `requirements.toml` candidato, sem servidor MCP configurado, e validá-lo em
   WSL/ambiente descartável. A aprovação exige confirmar que o Codex inicia,
   não inicia MCP algum por padrão e recusa um servidor não listado. Até então,
   a allowlist atual de Semgrep permanece como fronteira administrada; ela não
   instala nem inicia o servidor sozinha.

   O candidato está em
   policy/codex-requirements-unix-no-mcp-candidate.toml. Ele é igual à baseline
   Unix ativa, exceto pela ausência da tabela mcp_servers. O teste deve ser
   feito somente por um administrador em WSL descartável ou com backup local
   confirmado:

       # No WSL, dentro do checkout do AgentShield.
       sudo install -D -m 0600 /etc/codex/requirements.toml \
         /etc/codex/requirements.toml.agentshield-backup
       sudo install -m 0644 policy/codex-requirements-unix-no-mcp-candidate.toml \
         /etc/codex/requirements.toml

       # O diretório temporário preserva a configuração do usuário.
       candidate_home="$(mktemp -d)"
       trap 'rm -rf "$candidate_home"' EXIT
       CODEX_HOME="$candidate_home" codex mcp list
       CODEX_HOME="$candidate_home" codex mcp add rejected-probe -- /usr/bin/true
       CODEX_HOME="$candidate_home" codex mcp list

       # Restaure imediatamente a política ativa após coletar os códigos de saída.
       sudo install -m 0644 /etc/codex/requirements.toml.agentshield-backup \
         /etc/codex/requirements.toml

   Aprovar somente se o Codex iniciar com o candidato, a primeira listagem não
   contiver MCP e a inclusão do rejected-probe falhar por política gerenciada.
   Não envie saídas de configuração pessoal, credenciais ou caminhos do usuário.
2. **WSL e sandbox Windows:** executar instalação, deploy e detectores em WSL;
   registrar o resultado do fallback Windows elevado sem enfraquecer para
   `unelevated`.

### Evolução de produto

3. **Perfis de implantação:** implementar `strict`, `balanced` e `developer`
   somente após definir, testar e documentar as diferenças de privilégio.
4. **Templates de plugin:** manter plugins desabilitados por padrão; criar
   `PluginTemplate` apenas quando houver integração, proveniência, versão e
   permissões revisadas.
5. **Templates MCP por vendor:** o template `code-quality` já é opt-in para
   Claude e Antigravity. Adicionar Codex apenas depois da validação de allowlist
   vazia e de uma estratégia de merge TOML que não toque em `config.toml` do
   desenvolvedor.

### Manutenção contínua

6. Verificar versões e semântica oficial dos vendors antes de alterar perfis,
   sandbox, precedência ou permissões.
7. A cada mudança: atualizar payload, política, documentação e testes; executar
   `python tests/validate-config.py`, `python tests/parity-behavior.py` e
   `git diff --check`.

## Concluído nesta revisão

- Revisados Git, dependências, Docker/Kubernetes, infraestrutura, rede e
  execução arbitrária com foco em bloquear risco real e preservar produtividade.
- Auditorias de dependência sem remediação automática são allowlists
  padronizadas entre Claude, Codex e Antigravity.
- MCPs foram separados da baseline para templates opt-in nos vendors que têm
  configuração segura disponível; plugins permanecem desabilitados por padrão.
- Referências NIST/OWASP foram inseridas nos cabeçalhos das fontes centrais de
  política e documentação duplicada foi corrigida.

## Contrato proposto para perfis

| Controle | `strict` | `balanced` (padrão) | `developer` |
| --- | --- | --- | --- |
| Segredos, credenciais e runtime sensível | bloquear | bloquear | bloquear |
| Sandbox e rede | sandbox; rede fechada | sandbox; rede fechada | sandbox; rede fechada |
| Bypass, elevação e execução fora do sandbox | bloquear | bloquear | bloquear |
| Git remoto, infraestrutura e instalações | confirmação | confirmação | confirmação |
| Inspeção local e scanners revisados | confirmação quando o vendor não permite allow seguro | permitir quando suportado | permitir quando suportado |
| Comandos locais conhecidos de build/test | confirmação | permitir conforme allowlist atual | permitir conforme allowlist atual |

`developer` não reduz a baseline de segurança. O objetivo é apenas evitar
prompts redundantes onde o vendor já tem uma allowlist precisa e o comando não
causa rede, privilégio, publicação, infraestrutura ou acesso a dados sensíveis.
Qualquer perfil adicional deve passar pelos mesmos validadores e não pode
substituir os perfis protegidos do Codex.

## Estado técnico para retomada

O ambiente nativo do Windows apresentou falha ao criar processos do Codex:

```text
CreateProcessWithLogonW failed: 267
```

e, em tentativas anteriores de sandbox:

```text
windows sandbox failed: helper_unknown_error: setup refresh had errors
```

Não é seguro contornar isso por alterações manuais em configurações globais.
A retomada deve ocorrer preferencialmente em WSL, com o repositório montado e
o Codex funcional. Depois disso, executar as validações previstas pelo projeto
antes de considerar qualquer alteração concluída.
