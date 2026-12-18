# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 白板协作服务 https://quibit.work

"""令牌桶（PBO-9，对应 PBG-13）。服务端和客户端本地模拟共用同一份实现。"""

from __future__ import annotations

import time


class TokenBucket:
    def __init__(self, rate: float, capacity: float, now=None, clock=time.monotonic):
        self.rate = float(rate)
        self.capacity = float(capacity)
        self.clock = clock
        self.tokens = self.capacity
        self.t = clock() if now is None else now

    def _refill(self, now: float) -> None:
        if now > self.t:
            self.tokens = min(self.capacity, self.tokens + (now - self.t) * self.rate)
            self.t = now

    def available(self, now: float | None = None) -> float:
        self._refill(self.clock() if now is None else now)
        return self.tokens

    def take(self, n: float = 1.0, now: float | None = None):
        """取 n 个令牌。返回 (是否成功, 需要等待的秒数)。"""
        now = self.clock() if now is None else now
        self._refill(now)
        if n > self.capacity:
            # 超过容量的请求永远拿不到，按「等满桶」计
            return False, (n - self.tokens) / self.rate if self.rate > 0 else float("inf")
        if self.tokens >= n:
            self.tokens -= n
            return True, 0.0
        need = n - self.tokens
        return False, need / self.rate if self.rate > 0 else float("inf")

    def refund(self, n: float = 1.0) -> None:
        self.tokens = min(self.capacity, self.tokens + n)
