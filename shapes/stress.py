"""
🏋️ STRESS TEST — Até quebrar (finding the breaking point)
Importa usuários do locustfile principal e aplica a curva de stress.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from locustfile import GuestUser, AuthUser, HeavyUser  # noqa: F401
from locust.shape import LoadTestShape


class LoadTestShape(LoadTestShape):
    """
    Curva de stress: 50 → 200 → 500 → 1000 → recovery

    Usuários
        ▲
  1.000 │                         ████
    500 │               ████████
    200 │          ████
    100 │     ████
     50 │████                              ████
     10 │                                       ████
        └──────────────────────────────────────────────► Tempo
          0    3    6    9   12   15   18   21 min

    O que observar:
    ✅ 429 aparecendo = rate limit funcionando, sistema se defendendo
    🔴 500/504 aparecendo = breaking point encontrado
    📈 RPS cai enquanto usuários sobem = sistema saturando
    🔄 Recovery: após queda, latência volta ao normal?
    """
    stages = [
        {"duration":  60, "users":   50, "spawn_rate":   5},   # baseline
        {"duration": 120, "users":  200, "spawn_rate":  15},   # carga leve
        {"duration": 120, "users":  500, "spawn_rate":  20},   # carga alta
        {"duration": 120, "users": 1000, "spawn_rate":  50},   # stress extremo
        {"duration": 180, "users": 1000, "spawn_rate":   1},   # sustenta no pico
        {"duration": 120, "users":  100, "spawn_rate": 200},   # recovery rápido
        {"duration":  60, "users":   10, "spawn_rate": 200},   # cool down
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
