# Medflow: gestão clínica com assistente virtual no WhatsApp

Sistema web de gestão para consultórios médicos, feito em Python/Flask, com agenda, prontuário eletrônico, documentos em PDF, financeiro e automações de atendimento via n8n.

> **Aviso: dados fictícios.** Todos os dados de pacientes, nomes, CPFs, registros clínicos e financeiros mostrados neste projeto e nas capturas de tela são fictícios, criados só para demonstração e testes. Nenhuma informação de paciente real foi usada. Este é um projeto de portfólio: **não o utilize com dados reais de pacientes** sem uma revisão de segurança e a adequação à LGPD.

**Status:** o sistema roda localmente (instruções abaixo). A versão hospedada em VPS foi desativada. As rotas de API usadas pela automação estão neste repositório; os fluxos do n8n estão sendo recriados e serão versionados na pasta `n8n/`.

## Como funciona

A ideia central é uma assistente virtual, a **Isabela**, que atende pacientes pelo WhatsApp (n8n + Evolution API) e conversa com o sistema por rotas de API protegidas:

```mermaid
flowchart LR
    P[Paciente<br/>WhatsApp] <--> E[Evolution API]
    E <--> N[n8n<br/>fluxos de automação]
    N <-->|API REST<br/>chave X-API-Key| F[Medflow<br/>Flask]
    F <--> D[(Banco de dados<br/>SQLite / PostgreSQL)]
    P -->|link| W[Portal público<br/>de agendamento]
    W --> F
    M[Médica] --> F
    F -->|webhook: documentos em PDF| N
```

- **Atendimento inicial:** em vez de fluxos de texto longos e sujeitos a erro, a assistente responde dúvidas simples (áreas de atuação, endereço, horário de atendimento) e envia o link do portal de agendamento.
- **Agendamento autônomo:** o paciente escolhe o horário no portal, e o sistema valida a disponibilidade antes de gravar.
- **Lembretes e status:** um fluxo consulta a API pelas consultas do dia seguinte e avisa os pacientes. As respostas (confirmar ou cancelar) atualizam o banco por rotas da API e liberam a agenda quando necessário.
- **Retorno programado:** o sistema calcula a data de retorno, e uma rotina da API lista os pacientes a contatar no dia.
- **Envio de documentos:** receitas, atestados e pedidos de exame são gerados em PDF e enviados por webhook ao n8n, que os entrega por e-mail ou WhatsApp.

## Telas

### Dashboard
![Dashboard com agenda semanal e indicadores](docs/img/dashboard.png)

### Prontuário médico
![Prontuário eletrônico](docs/img/prontuarios.png)
![Evolução médica](docs/img/evolucao-medica.png)
![Histórico de consultas](docs/img/historico.png)

### Configurações para criação de documentos
![Dados da Clínica e do médico](docs/img/configuracoes.png)

### Criação de documentos
![Criação de documentos](docs/img/prescricao-medica.png)
![Documentos impressos](docs/img/impressos.png)

### Gestão financeira
![Gestão financeira](docs/img/financeiro.png)
![Recibo](docs/img/recibo.png)

### Agenda completa
![Agenda completa](docs/img/agenda-completa.png)
![Bloqueio de agenda](docs/img/bloqueio_agenda.png)

## Funcionalidades

### Prontuário eletrônico e evolução
- Histórico clínico com visualização minimalista e otimizada para impressão.
- Registro estruturado de queixas, exames físicos/neurológicos, prescrições e CID.
- Anexos e laudos de exames por atendimento.
- Fluxo obrigatório de **acolhimento (check-in)**, que atualiza dados financeiros e alertas de alergia antes de a consulta começar.

### Agenda médica
- Visualização dinâmica (FullCalendar) com cartões coloridos por status (aguardando, atendido, cancelado, bloqueado).
- **Bloqueios de agenda:** fecha períodos específicos (reuniões, congressos, férias) e integra com o portal de agendamento.
- **Portal público de agendamento**, com validação de disponibilidade e prevenção de conflito de horários.
- Fila de espera e encaixes.

### Documentos e financeiro
- Receitas, atestados, pedidos de exame e outros impressos em PDF (fpdf2).
- Gestão financeira dos atendimentos, com tipo de paciente particular ou convênio.

### Painel
- Total de pacientes cadastrados, distribuição por tipo (gráfico) e consultas do dia.

## Tecnologias

| Camada | Tecnologias |
|---|---|
| Back-end | Python 3.10+, Flask, Flask-Login, Flask-WTF, SQLAlchemy (ORM) |
| Front-end | Jinja2, Bootstrap 5, FullCalendar, Chart.js, jQuery |
| Banco de dados | SQLite (desenvolvimento) e PostgreSQL (produção) |
| Documentos | fpdf2 |
| Automação | n8n, Evolution API (WhatsApp) |
| Publicação | Gunicorn, VPS Hostinger com Easypanel (ambiente anterior) |

## Como rodar na sua máquina

### Pré-requisitos
- Python 3.10 ou superior
- Git

### 1. Clonar e instalar

```powershell
git clone https://github.com/ThaysChiafitela/medflow_prontuario_eletronico.git
cd medflow_prontuario_eletronico

python -m venv .venv
.venv\Scripts\activate

python -m pip install -r requirements.txt
```

No Linux ou macOS, ative o ambiente com `source .venv/bin/activate`.

### 2. Configurar o `.env`

Crie um arquivo `.env` na raiz com:

```
SECRET_KEY=um-texto-longo-e-aleatorio
DATABASE_URL=sqlite:///medflow.db

# Login do sistema, criado automaticamente na primeira execução
ADMIN_EMAIL=admin@exemplo.com
ADMIN_PASSWORD=uma-senha-forte

# Chave exigida pelas rotas /api (header X-API-Key)
API_KEY=uma-chave-qualquer

# Integrações (opcionais para rodar o sistema)
URL_N8N=
EVOLUTION_API_URL=
EVOLUTION_API_KEY=
```

Sem as integrações, o sistema funciona normalmente; apenas o envio de documentos por e-mail e WhatsApp e as automações ficam inativos.

### 3. Iniciar

```powershell
python app.py
```

Abra `http://localhost:5000` e entre com o `ADMIN_EMAIL` e a `ADMIN_PASSWORD` do `.env`. O banco SQLite é criado vazio na primeira execução.

## Estrutura do projeto

```
├── app.py            # rotas, regras de negócio e API
├── models.py         # modelos do banco (SQLAlchemy)
├── forms.py          # formulários (Flask-WTF)
├── database.py       # instância do banco
├── templates/        # páginas (Jinja2)
├── static/           # CSS, imagens
├── docs/img/         # capturas de tela do README
├── Procfile          # comando de produção (Gunicorn)
└── requirements.txt
```

## Rotas de API usadas pela automação

Todas exigem o header `X-API-Key`.

| Método | Rota | Uso |
|---|---|---|
| GET | `/api/consultas/amanha` | consultas de amanhã para lembrete |
| PUT | `/api/agenda/confirmar/<id>` | confirmar consulta |
| PUT | `/api/agenda/cancelar/<id>` | cancelar consulta e liberar o horário |
| POST | `/api/agenda/cancelar_via_ia` | cancelamento pedido pelo paciente (por CPF) |
| GET | `/api/retornos/pendentes-hoje` | pacientes a contatar para retorno |
| GET | `/api/paciente/verificar` | verificar cadastro por CPF, com dados mascarados |
| POST | `/api/fila_espera/adicionar` | incluir paciente na fila de espera |

## Segurança

O que está implementado:

- Senhas guardadas com hash (Werkzeug), nunca em texto puro.
- Login obrigatório nas telas internas (Flask-Login).
- Cabeçalhos de segurança HTTP e cookies de sessão com `HttpOnly` e `SameSite`.
- Segredos e chaves em variáveis de ambiente, fora do código e do repositório.
- Rotas de API protegidas por chave; dados do paciente mascarados na verificação pública.
- Testes básicos de vulnerabilidade, guiados pelo OWASP Top 10.

## Limitações conhecidas

Sou transparente sobre o que ainda precisa melhorar:

- **Agendamento público sem verificação de identidade:** quem souber o CPF de um paciente pode marcar uma consulta no nome dele. Medidas planejadas: limite de tentativas por IP e confirmação do agendamento por WhatsApp.
- **Conflito de horário verificado só na aplicação:** o portal esconde os horários ocupados e o servidor confere de novo antes de gravar, o que cobre o uso normal. Duas requisições exatamente simultâneas poderiam passar pela checagem ao mesmo tempo; a proteção definitiva é uma restrição de unicidade no banco (planejada).
- **Um único usuário:** não há cadastro de usuários, perfis de acesso nem redefinição de senha.
- **Sem testes automatizados.**
- **Backup:** o ambiente de produção anterior não teve a restauração de backups validada.
- **LGPD:** projeto de demonstração; não está pronto para dados reais.

## Roadmap

- [ ] Restrição de unicidade de horário no banco
- [ ] Versionar os fluxos do n8n (pasta `n8n/`) e adicionar `docker-compose` para rodar tudo localmente
- [ ] Múltiplos usuários com perfis (médico, recepção, enfermagem) e redefinição de senha
- [ ] Testes automatizados das rotas principais
- [ ] **Responsividade mobile:** melhorar as telas clínicas para uso em tablets durante o atendimento
- [ ] **Integração fiscal:** emissão automatizada de NFS-e via APIs de prefeituras
- [ ] **Assinatura digital (ICP-Brasil):** assinatura eletrônica de prontuários e receituários
- [ ] **Multi-clínicas:** suporte a várias unidades e profissionais

## Como foi construído

Planejei a arquitetura (sistema web, assistente no WhatsApp, banco, publicação e segurança) e desenvolvi o projeto em cerca de 3 meses, com apoio de assistentes de IA (Gemini, Antigravity) na escrita e na refatoração do código. O processo foi de teste, erro e correção até o sistema funcionar de ponta a ponta, incluindo a publicação em VPS, a configuração de firewall e as integrações com n8n e WhatsApp.

## Autora

**Thays Plucinick**: desenvolvedora Python (cursando Engenharia de Software), com foco em backend, automação e tecnologia em saúde.
[GitHub](https://github.com/ThaysChiafitela) · [LinkedIn](https://linkedin.com/in/thays-plucinick)

