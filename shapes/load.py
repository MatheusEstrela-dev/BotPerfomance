"""🏎️ LOAD TEST — Dia normal de operação (500 usuários, ~13 min)"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from locustfile import GuestUser, AuthUser, HeavyUser  # noqa: F401
from locust.shape import LoadTestShape


class LoadTestShape(LoadTestShape):
    stages = [
        {"duration":  60, "users":  50,  "spawn_rate":  5},
        {"duration": 180, "users": 200,  "spawn_rate": 10},
        {"duration": 300, "users": 500,  "spawn_rate": 10},
        {"duration": 180, "users": 200,  "spawn_rate": 30},
        {"duration":  60, "users":  50,  "spawn_rate": 50},
        {"duration":  30, "users":   0,  "spawn_rate": 50},
    ]

    def tick(self):
        run_time = self.get_run_time()
        elapsed  = 0
        for stage in self.stages:
            elapsed += stage["duration"]
            if run_time < elapsed:
                return stage["users"], stage["spawn_rate"]
        return None
