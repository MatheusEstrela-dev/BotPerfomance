# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  NewSDC Load Tester — Justfile                                           ║
# ║  Uso: just <comando>                                                     ║
# ║  Lista completa: just --list                                             ║
# ╚══════════════════════════════════════════════════════════════════════════╝

set dotenv-load := true
set shell := ["bash", "-cu"]

LOCUST    := "/home/matheus/.local/bin/locust"
HOST      := env_var_or_default("BASE_URL", "https://sdcdefesa.azurewebsites.net")
LOCUSTF   := "locustfile.py"
REPORTS   := "reports"
NODE      := `which node`

# ── Cor para output ──────────────────────────────────────────────────────────
BOLD  := "\\033[1m"
GREEN := "\\033[0;32m"
CYAN  := "\\033[0;36m"
YELLOW:= "\\033[0;33m"
RED   := "\\033[0;31m"
RESET := "\\033[0m"

# ─────────────────────────────────────────────────────────────────────────────
# DEFAULT — mostra ajuda ao rodar só `just`
# ─────────────────────────────────────────────────────────────────────────────
[private]
default:
    @echo ""
    @echo -e "{{BOLD}}{{CYAN}}╔══════════════════════════════════════════════════════════╗{{RESET}}"
    @echo -e "{{BOLD}}{{CYAN}}║         NewSDC — Bot de Testes de Carga                  ║{{RESET}}"
    @echo -e "{{BOLD}}{{CYAN}}╚══════════════════════════════════════════════════════════╝{{RESET}}"
    @echo ""
    @echo -e "{{BOLD}}CONFIGURAÇÃO{{RESET}}"
    @echo -e "  {{GREEN}}just setup{{RESET}}          Instala todas as dependências (npm + pip)"
    @echo -e "  {{GREEN}}just check{{RESET}}          Verifica se tudo está pronto para rodar"
    @echo -e "  {{GREEN}}just env{{RESET}}            Mostra a configuração atual (.env)"
    @echo ""
    @echo -e "{{BOLD}}LOCUST (UI interativa em localhost:8089){{RESET}}"
    @echo -e "  {{CYAN}}just ui{{RESET}}             Sobe o Locust com UI — abra localhost:8089"
    @echo -e "  {{CYAN}}just stop{{RESET}}           Para o Locust em background"
    @echo ""
    @echo -e "{{BOLD}}TESTES — Locust headless (sem UI){{RESET}}"
    @echo -e "  {{YELLOW}}just load{{RESET}}           🏎  Load Test   — 500 users, dia normal (~13 min)"
    @echo -e "  {{YELLOW}}just stress{{RESET}}         🏋  Stress Test  — 50→1000 users, breaking point (~13 min)"
    @echo -e "  {{YELLOW}}just spike{{RESET}}          🌊  Spike Test   — 0→500 em 5s (~2.5 min)"
    @echo -e "  {{YELLOW}}just soak{{RESET}}           ⏳  Soak Test    — 30 users por 6h"
    @echo -e "  {{YELLOW}}just soak-short{{RESET}}     ⏳  Soak rápido  — 30 users por 30 min"
    @echo -e "  {{YELLOW}}just quick{{RESET}}          ⚡  Smoke rápido — 10 users por 2 min (sanidade)"
    @echo ""
    @echo -e "{{BOLD}}TESTES — Browser real (Playwright/Chromium){{RESET}}"
    @echo -e "  {{GREEN}}just browser N={{RESET}}5    Roda N browsers simultâneos headless"
    @echo -e "  {{GREEN}}just browser-watch{{RESET}}  Abre 3 Chrome visíveis (você vê o bot navegando)"
    @echo -e "  {{GREEN}}just ramp{{RESET}}           Escala gradual: 2→5→10→20→30 browsers"
    @echo ""
    @echo -e "{{BOLD}}RELATÓRIOS{{RESET}}"
    @echo -e "  {{CYAN}}just report{{RESET}}         Abre o último relatório HTML gerado"
    @echo -e "  {{CYAN}}just report-load{{RESET}}    Relatório do load test"
    @echo -e "  {{CYAN}}just report-stress{{RESET}}  Relatório do stress test"
    @echo -e "  {{CYAN}}just csv{{RESET}}            Exporta métricas em CSV (Locust)"
    @echo ""
    @echo -e "{{BOLD}}UTILITÁRIOS{{RESET}}"
    @echo -e "  {{RED}}just clean{{RESET}}          Apaga relatórios antigos"
    @echo -e "  {{RED}}just kill{{RESET}}           Mata todos os processos Locust/browser"
    @echo -e "  {{GREEN}}just ping{{RESET}}           Testa conectividade com o site alvo"
    @echo -e "  {{GREEN}}just health{{RESET}}         Faz um health check manual no /api/health"
    @echo ""

# ─────────────────────────────────────────────────────────────────────────────
# SETUP — instala e verifica dependências
# ─────────────────────────────────────────────────────────────────────────────

# Instala todas as dependências (Node + Python)
setup:
    @echo -e "{{BOLD}}[1/4] Instalando dependências Node.js (Artillery + Playwright)...{{RESET}}"
    npm install
    @echo -e "{{BOLD}}[2/4] Instalando browsers Playwright...{{RESET}}"
    npx playwright install chromium --with-deps 2>/dev/null || npx playwright install chromium
    @echo -e "{{BOLD}}[3/4] Instalando Locust e dependências Python...{{RESET}}"
    pip install locust psutil python-dotenv --break-system-packages -q
    @echo -e "{{BOLD}}[4/4] Criando diretório de relatórios...{{RESET}}"
    mkdir -p {{REPORTS}}
    @echo ""
    @echo -e "{{GREEN}}✅ Setup concluído! Rode: just check{{RESET}}"

# Verifica se todas as ferramentas estão disponíveis
check:
    @echo ""
    @echo -e "{{BOLD}}Verificando ambiente...{{RESET}}"
    @echo -n "  Node.js    : " && node --version
    @echo -n "  npm        : " && npm --version
    @echo -n "  Locust     : " && {{LOCUST}} --version 2>&1 | head -1
    @echo -n "  Playwright : " && npx playwright --version
    @echo -n "  Python     : " && python3 --version
    @echo -n "  just       : " && just --version
    @echo ""
    @echo -n "  .env existe : "
    @test -f .env && echo -e "{{GREEN}}✅ sim{{RESET}}" || echo -e "{{RED}}❌ não — copie .env.example para .env e preencha{{RESET}}"
    @echo -n "  node_modules: "
    @test -d node_modules && echo -e "{{GREEN}}✅ sim{{RESET}}" || echo -e "{{RED}}❌ não — rode: just setup{{RESET}}"
    @echo ""
    @echo -n "  Conectividade ({{HOST}}) : "
    @curl -s -o /dev/null -w "%{http_code}" --max-time 5 {{HOST}}/api/health | grep -q "200" && echo -e "{{GREEN}}✅ online{{RESET}}" || echo -e "{{YELLOW}}⚠ sem resposta (verifique VPN/rede){{RESET}}"
    @echo ""

# Mostra as variáveis de ambiente carregadas
env:
    @echo ""
    @echo -e "{{BOLD}}Configuração atual:{{RESET}}"
    @echo "  BASE_URL      = {{HOST}}"
    @echo -n "  TEST_USER     = " && echo "${TEST_USER:-❌ não definido}"
    @echo -n "  TEST_PASSWORD = " && ([ -n "${TEST_PASSWORD}" ] && echo "****** (definido)" || echo "❌ não definido")
    @echo -n "  SOAK_USERS    = " && echo "${SOAK_USERS:-30 (padrão)}"
    @echo -n "  SOAK_HOURS    = " && echo "${SOAK_HOURS:-6 (padrão)}"
    @echo ""

# ─────────────────────────────────────────────────────────────────────────────
# LOCUST UI — controle interativo em localhost:8089
# ─────────────────────────────────────────────────────────────────────────────

# Sobe o Locust com interface web (abre localhost:8089)
ui:
    @echo -e "{{BOLD}}{{CYAN}}Subindo Locust UI em localhost:8089...{{RESET}}"
    @echo -e "  Alvo: {{HOST}}"
    @echo -e "  Classes: GuestUser (30%) | AuthUser (50%) | HeavyUser (20%)"
    @echo ""
    @echo -e "{{YELLOW}}→ Abra http://localhost:8089 no browser para controlar o teste{{RESET}}"
    @echo -e "{{YELLOW}}→ Ctrl+C para parar{{RESET}}"
    @echo ""
    {{LOCUST}} -f {{LOCUSTF}} --host {{HOST}} --web-port 8089 --web-host 127.0.0.1

# Sobe o Locust em background e abre o browser automaticamente
ui-auto:
    @echo -e "{{BOLD}}Iniciando Locust em background...{{RESET}}"
    @pkill -f "locust -f {{LOCUSTF}}" 2>/dev/null || true
    @sleep 1
    {{LOCUST}} -f {{LOCUSTF}} --host {{HOST}} --web-port 8089 --web-host 127.0.0.1 &
    @sleep 2
    @echo -e "{{GREEN}}✅ Locust rodando (PID: $(pgrep -f 'locust -f {{LOCUSTF}}')){{RESET}}"
    @echo -e "  Abrindo browser..."
    xdg-open http://localhost:8089

# Para o Locust rodando em background
stop:
    @echo -n "Parando Locust... "
    @pkill -f "locust -f {{LOCUSTF}}" 2>/dev/null && echo -e "{{GREEN}}✅ parado{{RESET}}" || echo -e "{{YELLOW}}nenhum processo encontrado{{RESET}}"

# ─────────────────────────────────────────────────────────────────────────────
# TESTES LOCUST — headless (sem UI, direto no terminal)
# ─────────────────────────────────────────────────────────────────────────────

# 🏎️  Load Test — simula dia normal com 500 usuários (~13 min)
load:
    @echo ""
    @echo -e "{{BOLD}}{{YELLOW}}🏎️  LOAD TEST — Dia Normal de Operação{{RESET}}"
    @echo -e "  Curva: 50 → 200 → 500 → 200 → 50 usuários"
    @echo -e "  Duração: ~13 minutos"
    @echo -e "  Alvo: {{HOST}}"
    @echo ""
    mkdir -p {{REPORTS}}
    {{LOCUST}} -f shapes/load.py \
        --host {{HOST}} \
        --headless \
        --html {{REPORTS}}/load.html \
        --csv  {{REPORTS}}/load
    @echo ""
    @echo -e "{{GREEN}}✅ Relatório salvo: {{REPORTS}}/load.html{{RESET}}"
    @echo -e "  Abrir: just report-load"

# 🏋️  Stress Test — escala até breaking point (~13 min)
stress:
    @echo ""
    @echo -e "{{BOLD}}{{YELLOW}}🏋️  STRESS TEST — Encontrando o Breaking Point{{RESET}}"
    @echo -e "  Curva: 50 → 200 → 500 → 1000 → recovery"
    @echo -e "  Duração: ~13 minutos"
    @echo -e "  ⚠️  Pode causar impacto em produção acima de 500 usuários"
    @echo ""
    mkdir -p {{REPORTS}}
    {{LOCUST}} -f shapes/stress.py \
        --host {{HOST}} \
        --headless \
        --html {{REPORTS}}/stress.html \
        --csv  {{REPORTS}}/stress
    @echo ""
    @echo -e "{{GREEN}}✅ Relatório: {{REPORTS}}/stress.html{{RESET}}"

# 🌊 Spike Test — enxurrada instantânea (~2.5 min)
spike:
    @echo ""
    @echo -e "{{BOLD}}{{YELLOW}}🌊 SPIKE TEST — Enxurrada Instantânea{{RESET}}"
    @echo -e "  Curva: 10 usuarios → 500 em 5 segundos → queda"
    @echo -e "  Duração: ~2.5 minutos"
    @echo ""
    mkdir -p {{REPORTS}}
    {{LOCUST}} -f shapes/spike.py \
        --host {{HOST}} \
        --headless \
        --html {{REPORTS}}/spike.html \
        --csv  {{REPORTS}}/spike
    @echo ""
    @echo -e "{{GREEN}}✅ Relatório: {{REPORTS}}/spike.html{{RESET}}"

# ⏳ Soak Test — resistência de 6 horas
soak:
    @echo ""
    @echo -e "{{BOLD}}{{YELLOW}}⏳ SOAK TEST — Resistência de Longa Duração{{RESET}}"
    @echo -e "  Carga: ${SOAK_USERS:-30} usuários por ${SOAK_HOURS:-6} horas"
    @echo -e "  Objetivo: detectar memory leaks, disk fill, pool exhaustion"
    @echo -e "  ⚠️  Este teste demora HORAS — rode em background se necessário"
    @echo ""
    mkdir -p {{REPORTS}}
    {{LOCUST}} -f shapes/soak.py \
        --host {{HOST}} \
        --headless \
        --html {{REPORTS}}/soak.html \
        --csv  {{REPORTS}}/soak

# ⏳ Soak curto — 30 minutos (para validar antes do soak longo)
soak-short:
    @echo -e "{{BOLD}}⏳ SOAK CURTO — 30 minutos{{RESET}}"
    @echo -e "  Use para validar antes de rodar o soak de 6h"
    mkdir -p {{REPORTS}}
    SOAK_HOURS=0.5 {{LOCUST}} -f shapes/soak.py \
        --host {{HOST}} \
        --headless \
        --html {{REPORTS}}/soak-short.html \
        --csv  {{REPORTS}}/soak-short

# ⚡ Quick smoke — sanidade rápida (2 min, 10 users)
quick:
    @echo -e "{{BOLD}}⚡ SMOKE RÁPIDO — Sanidade (2 min, 10 usuários){{RESET}}"
    mkdir -p {{REPORTS}}
    {{LOCUST}} -f {{LOCUSTF}} \
        --host {{HOST}} \
        --headless \
        --users 10 \
        --spawn-rate 2 \
        --run-time 2m \
        --html {{REPORTS}}/quick.html
    @echo -e "{{GREEN}}✅ Done — just report para abrir{{RESET}}"

# Roda os 3 testes principais em sequência (load → spike → stress)
all-tests:
    @echo -e "{{BOLD}}Rodando sequência completa de testes...{{RESET}}"
    @echo -e "{{YELLOW}}Ordem: quick → spike → load → stress{{RESET}}"
    @echo -e "{{YELLOW}}Tempo estimado total: ~30 minutos{{RESET}}"
    @echo ""
    just quick
    @echo -e "\n{{CYAN}}Aguardando 30s de cooldown...{{RESET}}"
    @sleep 30
    just spike
    @echo -e "\n{{CYAN}}Aguardando 60s de cooldown...{{RESET}}"
    @sleep 60
    just load
    @echo -e "\n{{CYAN}}Aguardando 60s de cooldown...{{RESET}}"
    @sleep 60
    just stress
    @echo ""
    @echo -e "{{GREEN}}{{BOLD}}✅ Todos os testes concluídos!{{RESET}}"
    @echo -e "  Relatórios em: {{REPORTS}}/"
    @echo -e "  just report para abrir o mais recente"

# ─────────────────────────────────────────────────────────────────────────────
# BROWSER — testes com Playwright (Chrome real, com render JS)
# ─────────────────────────────────────────────────────────────────────────────

# Roda N browsers simultâneos headless (padrão: 5)
browser N="5":
    @echo -e "{{BOLD}}{{GREEN}}🖥️  Browser Test — {{N}} usuários simultâneos (headless){{RESET}}"
    @echo -e "  Mede tempo real de render, login, navegação"
    {{NODE}} browser/concurrent-users.js --users={{N}}

# Abre 3 Chrome visíveis — você vê o bot navegando em tempo real
browser-watch:
    @echo -e "{{BOLD}}{{GREEN}}👁️  Browser Visual — 3 Chrome visíveis{{RESET}}"
    @echo -e "  Você vai ver os browsers abrindo e navegando pelo site"
    @echo -e "  Ctrl+C para parar"
    {{NODE}} browser/concurrent-users.js --users=3 --headless=false

# Rampa gradual de browsers: 2→5→10→20→30 (encontra limite do browser)
ramp:
    @echo -e "{{BOLD}}{{GREEN}}📈 Browser Ramp — escalada gradual{{RESET}}"
    @echo -e "  Curva: 2 → 5 → 10 → 20 → 30 browsers simultâneos"
    @echo -e "  Para ao atingir >20% de erro ou p99 > 10s"
    {{NODE}} browser/ramp-users.js

# Ramp com limite customizado
ramp-max MAX="50":
    {{NODE}} browser/ramp-users.js --max-users={{MAX}}

# ─────────────────────────────────────────────────────────────────────────────
# RELATÓRIOS
# ─────────────────────────────────────────────────────────────────────────────

# Abre o relatório mais recente
report:
    @LATEST=$(ls -t {{REPORTS}}/*.html 2>/dev/null | head -1); \
    if [ -n "$LATEST" ]; then \
        echo -e "{{GREEN}}Abrindo: $LATEST{{RESET}}"; \
        xdg-open "$LATEST"; \
    else \
        echo -e "{{RED}}Nenhum relatório encontrado. Rode um teste primeiro.{{RESET}}"; \
    fi

# Abre relatório do load test
report-load:
    @test -f {{REPORTS}}/load.html && xdg-open {{REPORTS}}/load.html || echo "Rode: just load"

# Abre relatório do stress test
report-stress:
    @test -f {{REPORTS}}/stress.html && xdg-open {{REPORTS}}/stress.html || echo "Rode: just stress"

# Abre relatório do spike test
report-spike:
    @test -f {{REPORTS}}/spike.html && xdg-open {{REPORTS}}/spike.html || echo "Rode: just spike"

# Abre relatório do soak test
report-soak:
    @test -f {{REPORTS}}/soak.html && xdg-open {{REPORTS}}/soak.html || echo "Rode: just soak"

# Lista todos os relatórios com data/hora
reports-list:
    @echo -e "{{BOLD}}Relatórios disponíveis em {{REPORTS}}/:{{RESET}}"
    @ls -lh {{REPORTS}}/*.html 2>/dev/null | awk '{print "  "$NF, $5, $6, $7, $8}' || echo "  Nenhum relatório ainda."

# Exporta CSV com todas as métricas brutas (Locust já gera no --csv)
csv:
    @echo -e "{{BOLD}}CSVs disponíveis:{{RESET}}"
    @ls -lh {{REPORTS}}/*.csv 2>/dev/null || echo "  Rode um teste com just load/stress/spike/soak"

# ─────────────────────────────────────────────────────────────────────────────
# UTILITÁRIOS
# ─────────────────────────────────────────────────────────────────────────────

# Ping no site alvo
ping:
    @echo -e "{{BOLD}}Ping em {{HOST}}...{{RESET}}"
    curl -o /dev/null -s -w "  HTTP %{http_code}  |  TTFB: %{time_starttransfer}s  |  Total: %{time_total}s\n" \
        {{HOST}}/api/health

# Health check detalhado
health:
    @echo -e "{{BOLD}}Health check em {{HOST}}/api/health{{RESET}}"
    @echo ""
    curl -s -w "\n\n  HTTP Status : %{http_code}\n  TTFB        : %{time_starttransfer}s\n  Total       : %{time_total}s\n  Bytes       : %{size_download}\n" \
        {{HOST}}/api/health | python3 -c "import sys,json; d=sys.stdin.read(); parts=d.split('\n\n'); print('  Response    :', parts[0].strip()[:200]); print('\n'.join(parts[1:]))" 2>/dev/null || \
    curl -s {{HOST}}/api/health

# Mostra processos Locust/Node ativos
status:
    @echo -e "{{BOLD}}Processos ativos:{{RESET}}"
    @pgrep -a -f "locust" 2>/dev/null | grep -v grep | sed 's/^/  [locust] /' || echo "  Nenhum processo Locust"
    @pgrep -a -f "concurrent-users\|ramp-users" 2>/dev/null | grep -v grep | sed 's/^/  [browser] /' || echo "  Nenhum processo browser"

# Para TODOS os processos de teste
kill:
    @echo -e "{{RED}}Encerrando todos os processos de teste...{{RESET}}"
    @pkill -f "locust"           2>/dev/null && echo "  ✅ Locust encerrado"   || echo "  — Locust: nenhum"
    @pkill -f "concurrent-users" 2>/dev/null && echo "  ✅ Browser encerrado"  || echo "  — Browser: nenhum"
    @pkill -f "ramp-users"       2>/dev/null && echo "  ✅ Ramp encerrado"     || echo "  — Ramp: nenhum"
    @pkill -f "google-chrome.*headless" 2>/dev/null && echo "  ✅ Chrome encerrado" || echo "  — Chrome: nenhum"

# Apaga relatórios antigos
clean:
    @echo -e "{{RED}}Apagando relatórios em {{REPORTS}}/...{{RESET}}"
    rm -f {{REPORTS}}/*.html {{REPORTS}}/*.csv {{REPORTS}}/*.json
    @echo -e "{{GREEN}}✅ Limpo{{RESET}}"

# Mostra o relatório de melhorias gerado pelos testes
melhorias:
    @test -f RELATORIO_MELHORIAS.md && xdg-open RELATORIO_MELHORIAS.md || echo "Arquivo não encontrado"
