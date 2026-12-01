import time
from connectors.base import TemporaryFailure


def retry(fn, attempts=3, sleep=time.sleep, budget=None):
    for i in range(attempts):
        if budget:
            budget.ensure()
        try:
            return fn()
        except TemporaryFailure:
            if budget:
                budget.ensure()
            if i == attempts - 1:
                raise
            delay = 2 ** i
            sleep(min(delay, budget.remaining()) if budget else delay)
