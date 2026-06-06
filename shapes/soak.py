"""⏳ SOAK TEST — 30 usuários por 6 horas (ajuste SOAK_HOURS)"""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from locustfile import GuestUser, AuthUser, HeavyUser  # noqa: F401
from locust.shape import LoadTestShape


class LoadTestShape(LoadTestShape):
    SOAK_USERS = int(os.getenv("SOAK_USERS", "30"))
    SOAK_HOURS = float(os.getenv("SOAK_HOURS", "6"))

    def tick(self):
        run_time   = self.get_run_time()
        soak_secs  = self.SOAK_HOURS * 3600
        warmup     = 600

        if run_time < warmup:
            target = int((run_time / warmup) * self.SOAK_USERS)
            return max(1, target), 2
        elif run_time < soak_secs:
            return self.SOAK_USERS, 1
        elif run_time < soak_secs + 300:
            frac = (run_time - soak_secs) / 300
            return max(0, int(self.SOAK_USERS * (1 - frac))), 10
        return None
