"""
🔧 TUNED TEST — S2 + Redis Cache + 4 Workers
Idêntico ao stress.py para comparação direta B1 vs S2 vs S2-tuned.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from locustfile import GuestUser, AuthUser, HeavyUser  # noqa: F401
from locust.shape import LoadTestShape


class LoadTestShape(LoadTestShape):
    """
    Mesma curva do stress test — permite comparação direta:

      S2 sem tuning  →  stress_s2_stats.csv
      S2 com tuning  →  stress_s2_tuned_stats.csv

    Mudanças aplicadas antes deste teste:
      CACHE_STORE=redis   (era file)
      RR_NUM_WORKERS=4    (era auto/1)
      RR_MAX_JOBS=500
    """
    stages = [
        {"duration":  60, "users":   50, "spawn_rate":   5},
        {"duration": 120, "users":  200, "spawn_rate":  15},
        {"duration": 120, "users":  500, "spawn_rate":  20},
        {"duration": 120, "users": 1000, "spawn_rate":  50},
        {"duration": 180, "users": 1000, "spawn_rate":   1},
        {"duration": 120, "users":  100, "spawn_rate": 200},
        {"duration":  60, "users":   10, "spawn_rate": 200},
        {"duration":  30, "users":    0, "spawn_rate": 200},
    ]

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None
