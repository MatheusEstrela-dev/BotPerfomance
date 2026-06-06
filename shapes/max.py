"""
💥 MAX THROUGHPUT TEST — Teto absoluto da arquitetura
S3 + Redis 1GB + 8 workers | Meta: ~1500 req/s global

Estratégia:
  - Sem auth overhead (90% guest/heavy sem login)
  - Wait time mínimo (0.05–0.3s)
  - Endpoints rápidos priorizados (/api/health, /api/v1/*)
  - 5000 usuários no pico

Curva: 100 → 500 → 1500 → 3000 → 5000 → sustenta → recovery
"""
import sys, os, time, random
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from locust import HttpUser, task, between, constant_throughput
from locust.shape import LoadTestShape


BASE_URL = os.getenv("BASE_URL", "https://sdcdefesa.azurewebsites.net")

# ──────────────────────────────────────────────────────────────────────────────
# RapidGuestUser — máximo throughput sem autenticação
# ──────────────────────────────────────────────────────────────────────────────
class RapidGuestUser(HttpUser):
    """
    Usuário público agressivo. Sem login, sem overhead de sessão.
    Representa bots externos, scrapers e acessos não autenticados.
    """
    weight    = 50
    wait_time = between(0.05, 0.3)   # 3–20 req/s por usuário

    def _hit(self, url, name):
        with self.client.get(url, catch_response=True, name=name) as r:
            if r.status_code in (200, 204, 301, 302, 429):
                r.success()
            else:
                r.failure(f"{r.status_code}")

    @task(5)
    def health(self):
        self._hit("/api/health", "[max] GET /api/health")

    @task(3)
    def home(self):
        self._hit("/", "[max] GET /")

    @task(2)
    def login_page(self):
        self._hit("/login", "[max] GET /login")

    @task(2)
    def csrf(self):
        self._hit("/sanctum/csrf-cookie", "[max] GET /csrf-cookie")


# ──────────────────────────────────────────────────────────────────────────────
# BurstAPIUser — hammers API endpoints sem autenticação
# ──────────────────────────────────────────────────────────────────────────────
class BurstAPIUser(HttpUser):
    """
    Testa throughput puro das rotas de API.
    Mede capacidade bruta dos 8 workers + Redis.
    """
    weight    = 30
    wait_time = between(0.05, 0.2)   # até 20 req/s por usuário

    API_ENDPOINTS = [
        ("/api/health",                    "[max] API /health"),
        ("/api/v1/pae/empreendimentos",   "[max] API /pae"),
        ("/api/v1/rat/protocolos",        "[max] API /rat"),
    ]

    @task(4)
    def rapid_health(self):
        with self.client.get(
            "/api/health", catch_response=True, name="[max] API /health (burst)"
        ) as r:
            if r.status_code in (200, 429):
                r.success()
            else:
                r.failure(f"{r.status_code}")

    @task(3)
    def api_endpoints(self):
        url, name = random.choice(self.API_ENDPOINTS)
        with self.client.get(url, catch_response=True, name=name) as r:
            if r.status_code in (200, 401, 302, 429):
                r.success()
            else:
                r.failure(f"{r.status_code}")

    @task(2)
    def swagger(self):
        with self.client.get(
            "/api/documentation", catch_response=True, name="[max] GET /docs"
        ) as r:
            if r.status_code in (200, 301, 302, 404, 429):
                r.success()
            else:
                r.failure(f"{r.status_code}")


# ──────────────────────────────────────────────────────────────────────────────
# SpikeUser — rajadas intensas, mede resiliência sob pico instantâneo
# ──────────────────────────────────────────────────────────────────────────────
class SpikeUser(HttpUser):
    """
    Rajadas de 10 requests seguidas com mínimo intervalo.
    Representa bots ou automações descontroladas.
    """
    weight    = 20
    wait_time = between(0.5, 1.5)

    @task
    def burst(self):
        endpoints = ["/api/health", "/", "/login", "/sanctum/csrf-cookie"]
        for ep in random.choices(endpoints, k=10):
            with self.client.get(ep, catch_response=True, name=f"[max] SPIKE {ep}") as r:
                if r.status_code in (200, 204, 302, 429):
                    r.success()
                else:
                    r.failure(f"{r.status_code}")
            time.sleep(0.02)


# ──────────────────────────────────────────────────────────────────────────────
# MaxThroughputShape — 5000 usuários | meta: 1500 req/s
# ──────────────────────────────────────────────────────────────────────────────
class LoadTestShape(LoadTestShape):
    """
    Curva de máximo throughput:

    Usuários
       ▲
  5000 │                         ████████████
  3000 │               ██████████
  1500 │          ██████
   500 │     ██████
   100 │█████                                  ████
       └─────────────────────────────────────────── Tempo
         0   2   4   6   8   10  12  14  16  18 min

    Mede:
      • RPS máximo sustentável
      • Ponto de saturação (RPS para de subir)
      • Latência por faixa de usuários
      • Capacidade dos 8 workers Octane + Redis 1GB
    """
    stages = [
        {"duration":  60, "users":   100, "spawn_rate":  10},  # warm-up
        {"duration":  90, "users":   500, "spawn_rate":  30},  # rampa 1
        {"duration":  90, "users":  1500, "spawn_rate":  50},  # rampa 2
        {"duration": 120, "users":  3000, "spawn_rate":  80},  # rampa 3
        {"duration": 180, "users":  5000, "spawn_rate": 100},  # pico máximo
        {"duration": 120, "users":  5000, "spawn_rate":   1},  # sustenta pico
        {"duration":  60, "users":  1000, "spawn_rate": 500},  # recovery
        {"duration":  30, "users":     0, "spawn_rate": 500},  # fim
    ]

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None
