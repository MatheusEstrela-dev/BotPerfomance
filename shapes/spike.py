"""🌊 SPIKE TEST — 10 → 500 em 5 segundos (~2.5 min)"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from locustfile import GuestUser, AuthUser, HeavyUser  # noqa: F401
from locust.shape import LoadTestShape


class LoadTestShape(LoadTestShape):
    stages = [
        {"duration":  30,  "users":  10, "spawn_rate":   2},
        {"duration":  35,  "users": 500, "spawn_rate": 100},
        {"duration":  65,  "users": 500, "spawn_rate":   1},
        {"duration":  85,  "users":  10, "spawn_rate": 200},
        {"duration": 145,  "users":  10, "spawn_rate":   1},
        {"duration": 150,  "users":   0, "spawn_rate": 200},
    ]

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None
