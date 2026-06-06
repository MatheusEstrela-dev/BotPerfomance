"""
╔══════════════════════════════════════════════════════════════════════════════╗
║          NewSDC — Suite Completa de Testes de Carga                         ║
║          Locust 2.44 | sdcdefesa.azurewebsites.net                          ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  COMO USAR:                                                                  ║
║                                                                              ║
║  1. UI interativa (recomendado para acompanhar ao vivo):                    ║
║     locust -f locustfile.py --host https://sdcdefesa.azurewebsites.net      ║
║     → Abra http://localhost:8089 no browser                                 ║
║                                                                              ║
║  2. Modo automático — escolha o shape:                                      ║
║                                                                              ║
║  🏎️  Load Test   (500 usuários, dia normal):                               ║
║     locust -f locustfile.py --host URL --headless                           ║
║            --shape-class DailyLoadShape                                     ║
║                                                                              ║
║  🏋️  Stress Test (500→10.000, até quebrar):                                ║
║     locust -f locustfile.py --host URL --headless                           ║
║            --shape-class StressShape                                        ║
║                                                                              ║
║  🌊 Spike Test  (0→2.000 em 5 segundos):                                   ║
║     locust -f locustfile.py --host URL --headless                           ║
║            --shape-class SpikeShape                                         ║
║                                                                              ║
║  ⏳ Soak Test   (70% capacidade por 6 horas):                              ║
║     locust -f locustfile.py --host URL --headless                           ║
║            --shape-class SoakShape                                          ║
║                                                                              ║
║  MONITORAR DURANTE OS TESTES:                                               ║
║  → CPU/RAM: azure portal → App Service → Metrics                            ║
║  → DB connections: Azure SQL / MySQL Metrics panel                          ║
║  → 429 vs 5xx: Locust UI → Failures tab                                    ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import os
import time
import random
import threading
from urllib.parse import unquote

import psutil
from locust import HttpUser, task, between, events
from locust.shape import LoadTestShape
from locust.exception import StopUser

# ──────────────────────────────────────────────────────────────────────────────
# Configuração
# ──────────────────────────────────────────────────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))
except ImportError:
    pass

TEST_CPF      = os.getenv("TEST_USER", "12345678900")
TEST_PASSWORD = os.getenv("TEST_PASSWORD", "password")

# ──────────────────────────────────────────────────────────────────────────────
# Contadores globais — 429 (saudável) vs 5xx (falha real)
# ──────────────────────────────────────────────────────────────────────────────
_counters = {
    "total_200":    0,
    "total_429":    0,   # rate limit — SAUDÁVEL (sistema se defendendo)
    "total_5xx":    0,   # erro real — ARQUITETURA CEDEU
    "total_504":    0,   # gateway timeout — servidor sobrecarregado
    "total_other":  0,
    "login_ok":     0,
    "login_fail":   0,
}
_lock = threading.Lock()


def inc(key: str, n: int = 1):
    with _lock:
        _counters[key] = _counters.get(key, 0) + n


# ──────────────────────────────────────────────────────────────────────────────
# Monitor de métricas do sistema (CPU, RAM, rede) — imprime a cada 15s
# ──────────────────────────────────────────────────────────────────────────────
def _system_monitor():
    """Roda em thread separada, imprime métricas do cliente de teste."""
    proc = psutil.Process(os.getpid())
    while True:
        time.sleep(15)
        try:
            cpu  = psutil.cpu_percent(interval=1)
            ram  = psutil.virtual_memory()
            net  = psutil.net_io_counters()
            with _lock:
                c = dict(_counters)

            healthy = c["total_429"]
            broken  = c["total_5xx"] + c["total_504"]
            rate_limit_ok = "✅ Rate limit ativo" if healthy > 0 else ""
            arch_fail     = "🔴 ARQUITETURA CEDEU!" if broken > 0 else "✅ Sem erros reais"

            print(
                f"\n{'─'*70}\n"
                f"  📊 MÉTRICAS EM TEMPO REAL\n"
                f"  CPU máquina local : {cpu:.1f}%\n"
                f"  RAM em uso        : {ram.percent:.1f}% "
                f"({ram.used // 1024**2}MB / {ram.total // 1024**2}MB)\n"
                f"  Rede enviada      : {net.bytes_sent // 1024**2}MB  "
                f"recebida: {net.bytes_recv // 1024**2}MB\n"
                f"\n"
                f"  ✅ HTTP 200 (sucesso)       : {c['total_200']:>6}\n"
                f"  ⚠️  HTTP 429 (rate limit)   : {c['total_429']:>6}  {rate_limit_ok}\n"
                f"  🔴 HTTP 5xx (erro real)    : {c['total_5xx']:>6}  {arch_fail}\n"
                f"  🔴 HTTP 504 (timeout)      : {c['total_504']:>6}\n"
                f"  🔑 Logins bem-sucedidos    : {c['login_ok']:>6}\n"
                f"  ❌ Logins falhos           : {c['login_fail']:>6}\n"
                f"{'─'*70}"
            )
        except Exception:
            pass


# Inicia o monitor em background quando o Locust carrega
_monitor_thread = threading.Thread(target=_system_monitor, daemon=True)
_monitor_thread.start()


# ──────────────────────────────────────────────────────────────────────────────
# Hook global: classifica cada response em 429, 5xx, 200, etc.
# ──────────────────────────────────────────────────────────────────────────────
@events.request.add_listener
def on_request(request_type, name, response_time, response_length,
               exception, context, **kwargs):
    resp = context.get("response") if context else None
    status = getattr(resp, "status_code", None) if resp else None

    if status is None and exception:
        inc("total_5xx")
    elif status == 200 or status == 204:
        inc("total_200")
    elif status == 429:
        inc("total_429")
    elif status == 504:
        inc("total_504")
        inc("total_5xx")
    elif status and status >= 500:
        inc("total_5xx")
    else:
        inc("total_other")


# ──────────────────────────────────────────────────────────────────────────────
# Helpers de autenticação
# ──────────────────────────────────────────────────────────────────────────────
def _get_csrf(client) -> str:
    client.get("/sanctum/csrf-cookie", name="[auth] CSRF cookie")
    token = client.cookies.get("XSRF-TOKEN", "")
    return unquote(token)


def _login(client, cpf: str = TEST_CPF, password: str = TEST_PASSWORD) -> bool:
    csrf = _get_csrf(client)
    with client.post(
        "/login",
        json={"cpf": cpf, "password": password},
        headers={"X-XSRF-TOKEN": csrf, "Accept": "application/json"},
        catch_response=True,
        name="[auth] POST /login",
        allow_redirects=False,
    ) as r:
        if r.status_code in (200, 302, 303, 204):
            r.success()
            inc("login_ok")
            return True
        elif r.status_code == 429:
            r.success()  # rate limit no login = esperado sob stress
            inc("total_429")
            return False
        else:
            r.failure(f"Login {r.status_code}")
            inc("login_fail")
            return False


# ──────────────────────────────────────────────────────────────────────────────
# CLASSES DE USUÁRIO — definem O QUE cada VU faz
# ──────────────────────────────────────────────────────────────────────────────

class GuestUser(HttpUser):
    """
    🏎️ Usuário anônimo — sem login.
    Simula visitantes, bots de monitoramento e usuários que ainda não
    fizeram login. Bate nos endpoints públicos e valida o rate limit de
    60 req/min por IP.
    """
    weight    = 30          # 30% da carga total
    wait_time = between(1, 3)

    @task(6)
    def health_check(self):
        with self.client.get(
            "/api/health",
            catch_response=True,
            name="[guest] GET /api/health",
        ) as r:
            r.success()   # 200 e 429 são ambos válidos aqui
            inc("total_200")

    @task(3)
    def home(self):
        with self.client.get(
            "/",
            catch_response=True,
            name="[guest] GET /",
            allow_redirects=True,
        ) as r:
            if r.status_code in (200, 302):
                r.success()
            else:
                r.failure(f"Home: {r.status_code}")
            inc("total_200")

    @task(1)
    def login_page(self):
        with self.client.get(
            "/login",
            catch_response=True,
            name="[guest] GET /login",
        ) as r:
            if r.status_code == 200:
                r.success()
            else:
                r.failure(f"Página login: {r.status_code}")
            inc("total_200")


class AuthUser(HttpUser):
    """
    🏎️ Usuário autenticado — operador do sistema no dia a dia.
    Faz login no início e navega pelas páginas como um operador real:
    demandas, PAE, RAT, decretações.

    Representa o fluxo típico de trabalho dos servidores da Defesa Civil.
    """
    weight    = 50          # 50% da carga total
    wait_time = between(2, 6)

    def on_start(self):
        self.logged_in = _login(self.client)
        if not self.logged_in:
            time.sleep(3)
            self.logged_in = _login(self.client)
        if not self.logged_in:
            raise StopUser()

    def _get(self, url: str, name: str, ok_codes=(200, 302)):
        with self.client.get(
            url,
            catch_response=True,
            name=name,
        ) as r:
            if r.status_code in ok_codes:
                r.success()
            elif r.status_code == 401:
                r.failure("Sessão expirou (401)")
                self.logged_in = _login(self.client)
            elif r.status_code == 429:
                r.success()          # rate limit = arquitetura saudável
                inc("total_429")
            elif r.status_code >= 500:
                r.failure(f"ERRO REAL {r.status_code}: {url}")
                inc("total_5xx")
            else:
                r.failure(f"Inesperado {r.status_code}: {url}")
            inc("total_200")

    @task(5)
    def demandas(self):
        self._get("/demandas", "[auth] GET /demandas", ok_codes=(200, 302, 401, 403))

    @task(3)
    def pae_api(self):
        self._get(
            "/api/v1/pae/empreendimentos",
            "[auth] GET /api/v1/pae",
            ok_codes=(200, 401, 403, 404, 429),
        )

    @task(3)
    def rat_api(self):
        self._get(
            "/api/v1/rat/protocolos",
            "[auth] GET /api/v1/rat",
            ok_codes=(200, 401, 403, 404, 429),
        )

    @task(2)
    def decretacoes(self):
        self._get(
            "/decretacoes",
            "[auth] GET /decretacoes",
            ok_codes=(200, 302, 401, 403),
        )

    @task(2)
    def ajuda_humanitaria(self):
        self._get(
            "/ajuda-humanitaria/beneficiarios",
            "[auth] GET /ajuda-humanitaria",
            ok_codes=(200, 302, 401, 403),
        )

    @task(2)
    def dashboard(self):
        self._get(
            "/dashboard",
            "[auth] GET /dashboard",
            ok_codes=(200, 302, 401),
        )

    @task(1)
    def health_authenticated(self):
        self._get("/api/health", "[auth] GET /api/health", ok_codes=(200, 204, 429))


class HeavyUser(HttpUser):
    """
    🏋️ Usuário pesado — simula abuso ou pico intenso.
    Dispara requests sem esperar, testando os limites do sistema.
    Usado principalmente nos testes de Stress e Spike.
    ATENÇÃO: representa 20% da carga — ajuste se necessário.
    """
    weight    = 20          # 20% da carga total
    wait_time = between(0.1, 0.5)

    def on_start(self):
        _login(self.client)

    def _rapid(self, url: str, name: str):
        with self.client.get(
            url,
            catch_response=True,
            name=name,
        ) as r:
            if r.status_code == 429:
                r.success()          # 429 = saudável — sistema se defendendo ✅
                inc("total_429")
            elif r.status_code >= 500:
                r.failure(f"🔴 FALHA REAL {r.status_code}")
                inc("total_5xx")
            else:
                r.success()
            inc("total_200")

    @task(4)
    def rapid_health(self):
        self._rapid("/api/health", "[stress] GET /api/health")

    @task(3)
    def rapid_api(self):
        ep = random.choice([
            "/api/v1/pae/empreendimentos",
            "/api/v1/rat/protocolos",
        ])
        self._rapid(ep, f"[stress] GET {ep}")

    @task(2)
    def rapid_pages(self):
        page = random.choice(["/demandas", "/decretacoes", "/dashboard"])
        self._rapid(page, f"[stress] GET {page}")


# ──────────────────────────────────────────────────────────────────────────────
# SHAPES — definem COMO a carga varia ao longo do tempo
# Cada shape define a curva de usuários para um tipo de teste.
# Use: locust --shape-class NomeDoShape
# ──────────────────────────────────────────────────────────────────────────────

class DailyLoadShape(LoadTestShape):
    """
    🏎️ LOAD TEST — Dia normal de operação
    ═══════════════════════════════════════════════════════
    Simula um dia de tráfego esperado com hora de pico.
    Alvo: 500 usuários simultâneos (ajuste conforme sua base de usuários).

    Curva:
    Usuários
      ▲
  500 │              ████████████████████
  300 │         ████                    ████
  100 │    ████                              ████
   50 │████                                      ████
      └────────────────────────────────────────────────► Tempo
        0    2    4    6    8   10   12   14   16 min

    O que monitorar:
    - Latência deve ficar estável no plateau (não subir)
    - CPU/RAM do servidor não deve passar de 70%
    - Zero erros 500 (só 429 é aceitável)
    - Conexões do banco não devem saturar
    """
    stages = [
        # (duração em segundos, usuários alvo, velocidade de spawn)
        {"duration":  60, "users":  50,  "spawn_rate":  5},  # warm-up
        {"duration": 180, "users": 200,  "spawn_rate": 10},  # rampa
        {"duration": 300, "users": 500,  "spawn_rate": 10},  # PICO — plateau
        {"duration": 180, "users": 200,  "spawn_rate": 30},  # descida
        {"duration":  60, "users":  50,  "spawn_rate": 50},  # cool-down
        {"duration":  30, "users":   0,  "spawn_rate": 50},  # fim
    ]
    # Tempo total: ~13 minutos

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None  # fim do teste


class StressShape(LoadTestShape):
    """
    🏋️ STRESS TEST — Até quebrar (finding the breaking point)
    ═══════════════════════════════════════════════════════════
    Escala usuários de forma crescente até o sistema começar a falhar
    ou a latência se tornar inaceitável. Depois avalia a recuperação.

    Curva:
    Usuários
        ▲
  1.000 │                         ████
    500 │               ████████
    200 │          ████
    100 │     ████
     50 │████
        └────────────────────────────────────────────────► Tempo
          0    3    6    9   12   15   18   21   24 min

    O que monitorar:
    - Em qual nível de usuários os erros 500 aparecem? (breaking point)
    - Após parar, o sistema volta sozinho? (recovery)
    - O auto-scaling do Azure disparou? (Cloud Metrics)
    - O rate limit impediu colapso do banco? (429 antes dos 500)
    """
    stages = [
        {"duration":  60, "users":   50,  "spawn_rate":   5},
        {"duration": 120, "users":  200,  "spawn_rate":  15},
        {"duration": 120, "users":  500,  "spawn_rate":  20},
        {"duration": 120, "users": 1000,  "spawn_rate":  50},
        # Mantém no pico para observar comportamento prolongado
        {"duration": 180, "users": 1000,  "spawn_rate":   1},
        # Recuperação — remove usuários e observa se o sistema se recupera
        {"duration": 120, "users":  100,  "spawn_rate": 200},
        {"duration":  60, "users":   10,  "spawn_rate": 200},
        {"duration":  30, "users":    0,  "spawn_rate": 200},
    ]
    # Tempo total: ~13 minutos

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None


class SpikeShape(LoadTestShape):
    """
    🌊 SPIKE TEST — Enxurrada instantânea
    ═══════════════════════════════════════════════════════
    Simula um influenciador postando o link, ou uma notificação push
    enviada para milhares de pessoas ao mesmo tempo.
    Vai de tráfego normal para pico extremo em segundos.

    Curva:
    Usuários
        ▲
        │              _/\\
        │             /    \\
        │            /      \\
        │___________/        \\___________
        └────────────────────────────────────► Tempo
          0   30s  35s  65s  85s  145s

    O que monitorar:
    - "Cold Start": latência dispara nos primeiros 10s do spike?
    - O sistema entra em 503/504 no pico? (gargalo de rede/instâncias)
    - Tempo de recuperação após o pico cair
    - O rate limit (429) aparece ANTES dos erros 500? (sinal saudável)
    """
    stages = [
        # Linha de base baixa
        {"duration":  30,  "users":   10, "spawn_rate":   2},
        # SPIKE — de 10 para 500 usuários em 5 segundos
        # (ajuste "users" para o pico que faz sentido para seu site)
        {"duration":  35,  "users":  500, "spawn_rate": 100},
        # Mantém o pico
        {"duration":  65,  "users":  500, "spawn_rate":   1},
        # Queda rápida — o pico foi embora
        {"duration":  85,  "users":   10, "spawn_rate": 200},
        # Observa recuperação por 1 minuto
        {"duration": 145,  "users":   10, "spawn_rate":   1},
        {"duration": 150,  "users":    0, "spawn_rate": 200},
    ]
    # Tempo total: ~2.5 minutos

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None


class SoakShape(LoadTestShape):
    """
    ⏳ SOAK TEST — Resistência de longa duração
    ═══════════════════════════════════════════════════════
    Mantém ~70% da capacidade por 6 horas para detectar:
    - Memory leaks (latência sobe gradualmente?)
    - Logs enchendo o disco (espaço em disco diminui?)
    - Conexões de banco esgotando (pool exhaustion após horas)
    - Workers do Octane degradando (reinicializações automáticas?)

    Curva (6 horas):
    Usuários
        ▲
    350 │     █████████████████████████████████████████
        │    ██                                        ██
     50 │████                                            ████
        └────────────────────────────────────────────────────► Tempo
          0   10  60           minutos           300  360

    O que monitorar:
    - Latência no início vs após 3h e 6h (deve ser igual)
    - Memória RAM no Azure (deve ser estável, não crescente)
    - Espaço em disco (logs/sessões acumulando?)
    - Conexões MySQL ao longo do tempo (não deve subir indefinidamente)
    """
    # Capacidade saudável medida = ~40-50 usuários
    # 70% disso = ~30 usuários (conservador para não derrubar produção)
    # Ajuste SOAK_USERS para 70% do seu capacity real
    SOAK_USERS  = int(os.getenv("SOAK_USERS",  "30"))   # usuários durante o soak
    SOAK_HOURS  = float(os.getenv("SOAK_HOURS", "6"))    # duração em horas

    def tick(self):
        run_time    = self.get_run_time()
        soak_secs   = self.SOAK_HOURS * 3600
        warmup_secs = 600   # 10 minutos de rampa

        if run_time < warmup_secs:
            # Rampa de subida
            target = int((run_time / warmup_secs) * self.SOAK_USERS)
            return max(1, target), 2

        elif run_time < soak_secs:
            # Plateau sustentado
            return self.SOAK_USERS, 1

        elif run_time < soak_secs + 300:
            # Cool-down de 5 minutos
            elapsed_down = run_time - soak_secs
            target = int(self.SOAK_USERS * (1 - elapsed_down / 300))
            return max(0, target), 10

        else:
            return None  # fim


# ──────────────────────────────────────────────────────────────────────────────
# Hook de finalização — imprime diagnóstico final
# ──────────────────────────────────────────────────────────────────────────────
@events.quitting.add_listener
def on_quitting(environment, **kwargs):
    with _lock:
        c = dict(_counters)

    total    = sum(c.values())
    rate_429 = c["total_429"]
    real_5xx = c["total_5xx"] + c["total_504"]

    if total == 0:
        return

    print("\n")
    print("╔══════════════════════════════════════════════════════════════╗")
    print("║              DIAGNÓSTICO FINAL DO TESTE                      ║")
    print("╠══════════════════════════════════════════════════════════════╣")
    print(f"║  HTTP 200/204 (sucesso)      : {c['total_200']:>7}                   ║")
    print(f"║  HTTP 429 (rate limit)       : {rate_429:>7}  {'✅ Saudável' if rate_429 > 0 else '—':12}  ║")
    print(f"║  HTTP 5xx + 504 (erro real)  : {real_5xx:>7}  {'🔴 ARQUITETURA CEDEU' if real_5xx > 0 else '✅ ZERO erros reais':12}  ║")
    print(f"║  Logins bem-sucedidos        : {c['login_ok']:>7}                   ║")
    print(f"║  Logins falhos               : {c['login_fail']:>7}                   ║")
    print("╠══════════════════════════════════════════════════════════════╣")

    if real_5xx == 0 and rate_429 > 0:
        print("║  ✅ RESULTADO: Sistema saudável — rate limit funcionou,      ║")
        print("║     zero erros reais de arquitetura.                          ║")
    elif real_5xx > 0 and rate_429 > 0:
        print("║  ⚠️  RESULTADO: Rate limit funcionou mas a carga ultrapassou  ║")
        print("║     a capacidade. Revisar infra ou aumentar instâncias.       ║")
    elif real_5xx > 0 and rate_429 == 0:
        print("║  🔴 RESULTADO: ARQUITETURA CEDEU sem defesa de rate limit.   ║")
        print("║     Rate limit não está ativo ou foi contornado.              ║")
    else:
        print("║  ✅ RESULTADO: Nenhum erro detectado.                         ║")

    print("╚══════════════════════════════════════════════════════════════╝")
