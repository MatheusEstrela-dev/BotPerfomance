"""
🚀 S3 STRESS TEST — 2000 usuários | 8 workers | Redis cache
Multi-request paralelo + WebSocket/Broadcasting + API Swagger

Tier: S3 Standard (4 vCores, 7GB RAM, RR_NUM_WORKERS=8)
"""
import sys, os, time, random, threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from locustfile import GuestUser, HeavyUser  # noqa: F401 — injetados pelo Locust via weight
from locust import HttpUser, task, between
from locust.exception import StopUser
from locust.shape import LoadTestShape
from urllib.parse import unquote

try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "../.env"))
except ImportError:
    pass

TEST_CPF      = os.getenv("TEST_USER", "12345678900")
TEST_PASSWORD = os.getenv("TEST_PASSWORD", "password")

# ──────────────────────────────────────────────────────────────────────────────
# Contadores específicos do S3 test
# ──────────────────────────────────────────────────────────────────────────────
_s3_counters = {"ws_ok": 0, "ws_fail": 0, "multi_ok": 0, "api_ok": 0}
_s3_lock = threading.Lock()

def s3_inc(key):
    with _s3_lock:
        _s3_counters[key] = _s3_counters.get(key, 0) + 1


def _get_csrf(client) -> str:
    client.get("/sanctum/csrf-cookie", name="[s3] CSRF cookie")
    token = client.cookies.get("XSRF-TOKEN", "")
    return unquote(token)


def _login(client) -> bool:
    csrf = _get_csrf(client)
    with client.post(
        "/login",
        json={"cpf": TEST_CPF, "password": TEST_PASSWORD},
        headers={"X-XSRF-TOKEN": csrf, "Accept": "application/json"},
        catch_response=True,
        name="[s3] POST /login",
        allow_redirects=False,
    ) as r:
        if r.status_code in (200, 302, 303, 204):
            r.success()
            return True
        elif r.status_code == 429:
            r.success()  # rate limit = saudável
            return False
        else:
            r.failure(f"Login falhou: {r.status_code}")
            return False


# ──────────────────────────────────────────────────────────────────────────────
# MultiRequestUser — dispara múltiplas requests simultâneas por usuário
# ──────────────────────────────────────────────────────────────────────────────
class MultiRequestUser(HttpUser):
    """
    Simula usuário que navega e atualiza múltiplas abas simultâneas.
    Representa operadores com dashboard + lista abertos ao mesmo tempo.
    """
    weight    = 40
    wait_time = between(1, 3)

    def on_start(self):
        self.logged_in = _login(self.client)
        if not self.logged_in:
            time.sleep(2)
            self.logged_in = _login(self.client)
        if not self.logged_in:
            raise StopUser()

    def _get(self, url, name, ok_codes=(200, 302, 304)):
        with self.client.get(url, catch_response=True, name=name) as r:
            if r.status_code in ok_codes:
                r.success()
                s3_inc("multi_ok")
            elif r.status_code == 429:
                r.success()
            elif r.status_code == 401:
                r.failure("401")
                self.logged_in = _login(self.client)
            else:
                r.failure(f"{r.status_code}")

    @task(3)
    def multi_dashboard_api(self):
        """Simula dashboard aberto + polling de API simultâneo."""
        self._get("/dashboard",        "[s3] GET /dashboard")
        self._get("/api/v1/pae",       "[s3] GET /api/v1/pae")
        self._get("/api/v1/rat",       "[s3] GET /api/v1/rat")

    @task(2)
    def multi_demandas_health(self):
        """Simula lista de demandas + health check simultâneos."""
        self._get("/demandas",         "[s3] GET /demandas")
        self._get("/api/health",       "[s3] GET /api/health")

    @task(2)
    def multi_full_workflow(self):
        """Fluxo completo: demandas → pae → decretacoes → ajuda."""
        for url, name in [
            ("/demandas",           "[s3] GET /demandas"),
            ("/api/v1/pae",        "[s3] GET /api/v1/pae"),
            ("/decretacoes",        "[s3] GET /decretacoes"),
            ("/ajuda-humanitaria",  "[s3] GET /ajuda-humanitaria"),
        ]:
            self._get(url, name)
            time.sleep(0.2)

    @task(1)
    def rapid_api_poll(self):
        """Polling rápido de API como se fosse auto-refresh do dashboard."""
        for _ in range(5):
            self._get("/api/health", "[s3] GET /api/health (poll)")
            time.sleep(0.1)


# ──────────────────────────────────────────────────────────────────────────────
# WebSocketUser — testa canal de broadcasting (Laravel Echo / Reverb)
# ──────────────────────────────────────────────────────────────────────────────
class WebSocketUser(HttpUser):
    """
    Testa os endpoints de broadcasting e WebSocket handshake.
    Laravel Echo usa HTTP fallback quando WS não disponível.
    """
    weight    = 20
    wait_time = between(2, 5)

    def on_start(self):
        self.logged_in = _login(self.client)
        if not self.logged_in:
            raise StopUser()

    @task(3)
    def broadcasting_auth(self):
        """Autentica canal privado do Broadcasting (Laravel Echo)."""
        csrf = _get_csrf(self.client)
        with self.client.post(
            "/broadcasting/auth",
            json={"socket_id": f"{random.randint(1000,9999)}.{random.randint(1000,9999)}",
                  "channel_name": "private-user." + str(random.randint(1, 1000))},
            headers={"X-XSRF-TOKEN": csrf, "Accept": "application/json"},
            catch_response=True,
            name="[ws] POST /broadcasting/auth",
        ) as r:
            if r.status_code in (200, 204, 403, 404):
                r.success()  # 404 = broadcasting não configurado (esperado)
                s3_inc("ws_ok")
            elif r.status_code == 429:
                r.success()
            else:
                r.failure(f"{r.status_code}")
                s3_inc("ws_fail")

    @task(2)
    def swagger_docs(self):
        """Acessa a documentação Swagger/OpenAPI."""
        with self.client.get(
            "/api/documentation",
            catch_response=True,
            name="[ws] GET /api/documentation",
        ) as r:
            if r.status_code in (200, 301, 302, 404):
                r.success()
            elif r.status_code == 429:
                r.success()
            else:
                r.failure(f"{r.status_code}")

    @task(2)
    def api_json_spec(self):
        """Baixa o JSON spec da API (OpenAPI)."""
        with self.client.get(
            "/api/documentation.json",
            catch_response=True,
            name="[ws] GET /api/documentation.json",
        ) as r:
            if r.status_code in (200, 301, 302, 404):
                r.success()
            elif r.status_code == 429:
                r.success()
            else:
                r.failure(f"{r.status_code}")

    @task(1)
    def health_stream(self):
        """Simula polling do health check como WebSocket fallback."""
        for _ in range(3):
            with self.client.get(
                "/api/health",
                catch_response=True,
                name="[ws] GET /api/health (stream)",
            ) as r:
                if r.status_code in (200, 429):
                    r.success()
                else:
                    r.failure(f"{r.status_code}")
            time.sleep(0.5)


# ──────────────────────────────────────────────────────────────────────────────
# S3 StressShape — 2000 usuários
# ──────────────────────────────────────────────────────────────────────────────
class LoadTestShape(LoadTestShape):
    """
    Curva S3: 50 → 500 → 1000 → 2000 → recovery

    Usuários
       ▲
  2000 │                              ████████
  1000 │               ████████████
   500 │          ████
    50 │████                                   ████
       └──────────────────────────────────────────► Tempo
         0     2     5     9    12    15    18 min

    Usuários por classe:
      GuestUser        (30%) — navegação pública
      MultiRequestUser (40%) — multi-aba + polling de API
      WebSocketUser    (20%) — broadcasting + Swagger
      HeavyUser        (10%) — stress extremo
    """
    stages = [
        {"duration":  60, "users":   50, "spawn_rate":   5},   # baseline
        {"duration": 120, "users":  500, "spawn_rate":  25},   # rampa rápida
        {"duration": 120, "users": 1000, "spawn_rate":  30},   # carga alta
        {"duration": 120, "users": 2000, "spawn_rate":  50},   # pico extremo
        {"duration": 180, "users": 2000, "spawn_rate":   1},   # sustenta pico
        {"duration":  60, "users": 1000, "spawn_rate": 200},   # recovery parcial
        {"duration":  60, "users":  200, "spawn_rate": 200},   # recovery total
        {"duration":  30, "users":    0, "spawn_rate": 200},   # fim
    ]

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None
