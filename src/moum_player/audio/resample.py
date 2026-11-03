"""Streaming windowed-sinc resampler (numpy only). Chunk boundaries do not change the result."""
from __future__ import annotations

import numpy as np

HALF_TAPS = 16   # kernel half width in input samples at unity cutoff


class StreamResampler:
    def __init__(self, src_rate: int, dst_rate: int, channels: int = 2):
        self.src, self.dst, self.channels = src_rate, dst_rate, channels
        self.step = src_rate / dst_rate            # input samples per output sample
        self.fc = min(1.0, dst_rate / src_rate)    # cutoff relative to the input Nyquist
        self.h = int(np.ceil(HALF_TAPS / self.fc))
        self._taps = np.arange(-self.h + 1, self.h + 1)
        self.reset()

    @property
    def identity(self) -> bool:
        return self.src == self.dst

    def reset(self) -> None:
        # history of h zeros before sample 0; pos indexes the buffer
        self._buf = np.zeros((self.h, self.channels), dtype=np.float32)
        self._pos = float(self.h)

    def process(self, x: np.ndarray, final: bool = False) -> np.ndarray:
        if self.identity:
            return x
        if x.size:
            self._buf = np.concatenate([self._buf, x.astype(np.float32, copy=False)])
        if final:
            self._buf = np.concatenate([self._buf, np.zeros((self.h + 1, self.channels), dtype=np.float32)])
        limit = len(self._buf) - self.h - 1       # last base index that has all taps available
        if self._pos > limit:
            return np.zeros((0, self.channels), dtype=np.float32)
        n_out = int((limit - self._pos) / self.step) + 1
        pos = self._pos + self.step * np.arange(n_out)
        base = np.floor(pos).astype(np.int64)
        idx = base[:, None] + self._taps[None, :]                  # (n, taps)
        d = idx - pos[:, None]
        w = self.fc * np.sinc(self.fc * d)
        w *= 0.5 + 0.5 * np.cos(np.pi * np.clip(d / (self.h / 1.0), -1.0, 1.0))
        w /= w.sum(axis=1, keepdims=True)
        out = np.einsum("nt,ntc->nc", w.astype(np.float32), self._buf[idx])
        self._pos = float(self._pos + self.step * n_out)
        drop = max(0, int(np.floor(self._pos)) - self.h)
        if drop:
            self._buf = self._buf[drop:]
            self._pos -= drop
        return out.astype(np.float32, copy=False)
