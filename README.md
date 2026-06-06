# BotPerformance — NewSDC Load Testing & Architecture Docs

Repositório de testes de carga e documentação de performance para o **NewSDC** (sdcdefesa.azurewebsites.net) — sistema de gestão de emergências da Defesa Civil MG.

---

## Documentos de referência

| Documento | Descrição |
|---|---|
| [COMPARATIVO_B1_vs_S2.md](COMPARATIVO_B1_vs_S2.md) | Resultados reais dos testes: B1 → S2 → S3 → S3 MAX → FrankenPHP 16w |
| [RELATORIO_MELHORIAS.md](RELATORIO_MELHORIAS.md) | M1–M13: melhorias priorizadas com impacto estimado |
| [SWOOLE_PERFORMANCE.md](SWOOLE_PERFORMANCE.md) | Análise completa: Swoole vs FrankenPHP, otimizações de CPU, browser e login |
| [POSTGRESQL_PERFORMANCE.md](POSTGRESQL_PERFORMANCE.md) | Índices, N+1, CTE, RLS, multi-tenant, expiração de 90 dias |
| [MULTITENANT_ESCALABILIDADE.md](MULTITENANT_ESCALABILIDADE.md) | Plano de escalabilidade multi-tenant em 5 fases |

---

## Stack testada

- **Backend:** Laravel 12 + FrankenPHP + Octane + PostgreSQL + Redis
- **Frontend:** Vue.js 3 + Inertia.js + TypeScript
- **Infra:** Azure App Service (B1 → S3) + Azure Redis Cache (C0 → C1)
- **Ferramenta de teste:** Locust 2.44.1

## Estrutura do repositório

```
Bot/
├── locustfile.py          # Usuários de teste (GuestUser, HeavyUser, AuthUser)
├── Justfile               # Comandos prontos para rodar os testes
├── shapes/
│   ├── load.py            # Carga gradual — 50 → 1000 usuários
│   ├── stress.py          # Stress test — 1000 usuários no pico
│   ├── spike.py           # Spike test — burst súbito
│   ├── soak.py            # Soak test — carga sustentada por horas
│   ├── tuned.py           # Mesmo shape do stress — para comparativos
│   ├── s3.py              # S3 com 2000 usuários + multi-request + WebSocket
│   └── max.py             # MAX throughput — 5000 usuários
├── scenarios/             # Cenários Artillery (legacy)
├── processors/            # Auth processor Artillery (legacy)
├── reports/               # CSVs e HTMLs gerados pelos testes (gitignored)
├── COMPARATIVO_B1_vs_S2.md
├── RELATORIO_MELHORIAS.md
├── SWOOLE_PERFORMANCE.md
├── POSTGRESQL_PERFORMANCE.md
└── MULTITENANT_ESCALABILIDADE.md
```

## Como rodar os testes

```bash
# Instalar Locust
pip install locust

# Copiar credenciais
cp .env.example .env
# Preencher TEST_USER e TEST_PASSWORD no .env

# Ver todos os comandos disponíveis
just --list

# Rodar stress test com UI
just stress

# Rodar com autostart (sem UI, gera relatório HTML)
just stress-headless
```

## Resultados dos testes (resumo)

| Tier | Workers | Cache | RPS medido | Pico de usuários |
|---|---|---|---|---|
| B1 (1 vCore) | auto | file | 11,56 | 1.000 (saturado) |
| S2 (2 vCores) | auto | file | 31,67 | 1.000 |
| S2 Tuned | 4 | Redis | 31,44 | 1.000 |
| S3 (4 vCores) | 8 | Redis 1GB | **80,34** | 2.000 |
| S3 MAX | 8 | Redis 1GB | 34,74* | 5.000 (saturado) |
| B1 FrankenPHP 16w | 16 | Redis 1GB | 15,02 | 1.000 (over-provisioned) |

> \* RPS regrediu acima de 2.000 usuários — ponto de saturação da arquitetura síncrona.

---

*Testes realizados em 06/06/2026 | Locust 2.44.1 | Azure App Service B1 → S3*
