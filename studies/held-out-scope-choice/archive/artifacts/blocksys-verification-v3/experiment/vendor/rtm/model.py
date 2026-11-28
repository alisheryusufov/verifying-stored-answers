"""Untrained NumPy reference for the projected scalar and matrix writers."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class WriteReceipt:
    accepted: bool
    reason: str
    delta: np.ndarray
    direction: np.ndarray | None
    update: np.ndarray


class LinearMemory:
    def __init__(self, capacity: int, output_dim: int, dtype=np.float64):
        if (
            type(capacity) is not int
            or type(output_dim) is not int
            or min(capacity, output_dim) < 1
        ):
            raise ValueError("capacity and output_dim must be positive integers")
        self.dtype = np.dtype(dtype)
        if self.dtype != np.dtype(np.float64):
            raise ValueError("this reference configuration requires float64")
        self.capacity, self.output_dim = capacity, output_dim
        self.V = np.zeros((capacity, output_dim), dtype=self.dtype)

    def _array(self, value, shape, name):
        result = np.asarray(value, dtype=self.dtype)
        if result.shape != shape:
            raise ValueError(f"{name} shape must be {shape}, got {result.shape}")
        return result

    def normalize_reader(self, raw):
        raw = self._array(raw, (self.capacity,), "reader")
        if not np.isfinite(raw).all():
            raise ValueError("nonfinite_reader")
        # Scaling avoids overflow while preserving the exact-norm convention.
        scale = np.max(np.abs(raw))
        if scale == 0:
            raise ValueError("reader_below_threshold")
        scaled = raw / scale
        scaled_norm = np.linalg.norm(scaled)
        if scale <= 1e-4 / scaled_norm:
            raise ValueError("reader_below_threshold")
        return scaled / scaled_norm

    def predict(self, reader):
        r = self.normalize_reader(reader)
        if self.V.shape != (self.capacity, self.output_dim) or not np.isfinite(self.V).all():
            raise ValueError("invalid_state")
        with np.errstate(over="ignore", invalid="ignore"):
            output = self.V.T @ r
        if not np.isfinite(output).all():
            raise ValueError("nonfinite_prediction")
        return output

    def _receipt(self, accepted, reason, delta=None, direction=None, update=None):
        delta = np.zeros(self.output_dim) if delta is None else np.array(delta, copy=True)
        update = np.zeros_like(self.V) if update is None else np.array(update, copy=True)
        direction = None if direction is None else np.array(direction, copy=True)
        for array in (delta, update, direction):
            if array is not None:
                array.setflags(write=False)
        return WriteReceipt(accepted, reason, delta, direction, update)

    def _prepare(self, reader, target, mask, eta):
        if not np.isscalar(eta) or not np.isfinite(eta) or not 0 <= eta <= 1:
            raise ValueError("eta must be finite in [0, 1]")
        target = self._array(target, (self.output_dim,), "target")
        mask = np.asarray(mask)
        if mask.shape != (self.output_dim,) or mask.dtype.kind != "b":
            raise ValueError("mask must be a boolean output vector")
        # Shapes are programming errors; numerical invalidity is a recorded veto.
        self._array(reader, (self.capacity,), "reader")
        try:
            r = self.normalize_reader(reader)
            prediction = self.predict(reader)
        except ValueError as exc:
            return self._receipt(False, str(exc))
        if not mask.any():
            return self._receipt(False, "no_observed_coordinates")
        if not np.isfinite(target[mask]).all():
            return self._receipt(False, "nonfinite_observed_target")
        delta = np.zeros(self.output_dim, dtype=self.dtype)
        with np.errstate(over="ignore", invalid="ignore"):
            delta[mask] = target[mask] - prediction[mask]
        if not np.isfinite(delta).all():
            return self._receipt(False, "nonfinite_innovation")
        return r, delta

    def _commit(self, delta, direction, update):
        with np.errstate(over="ignore", invalid="ignore"):
            candidate = self.V + update
        if not np.isfinite(update).all() or not np.isfinite(candidate).all():
            return self._receipt(False, "nonfinite_update", delta, direction)
        self.V[:] = candidate
        return self._receipt(
            True, "applied" if np.any(update) else "zero_update", delta, direction, update
        )

    def write(self, reader, target, mask, raw_writer=None, eta=1.0):
        prepared = self._prepare(reader, target, mask, eta)
        if isinstance(prepared, WriteReceipt):
            return prepared
        r, delta = prepared
        u = (
            np.zeros(self.capacity)
            if raw_writer is None
            else self._array(raw_writer, (self.capacity,), "raw_writer")
        )
        if not np.isfinite(u).all():
            return self._receipt(False, "nonfinite_writer", delta)
        with np.errstate(over="ignore", invalid="ignore"):
            rr = r @ r
            # Form the null component before adding the small interpolation term:
            # (r + u) - projection loses r for large parallel raw writers.
            null = u - r * ((r @ u) / rr)
            direction = r / rr + null
            norm = np.linalg.norm(direction)
        if not np.isfinite(direction).all() or not np.isfinite(norm) or norm > 10:
            return self._receipt(False, "direction_norm_exceeded", delta, direction)
        if not np.isclose(r @ direction, 1.0, rtol=1e-9, atol=1e-10):
            return self._receipt(False, "inaccurate_source_projection", delta, direction)
        with np.errstate(over="ignore", invalid="ignore"):
            update = eta * np.outer(direction, delta)
        return self._commit(delta, direction, update)

    def matrix_write(self, reader, target, mask, raw_matrix, eta=1.0, *, max_update_norm):
        if not np.isfinite(max_update_norm) or max_update_norm <= 0:
            raise ValueError("an explicit finite positive matrix update cap is required")
        prepared = self._prepare(reader, target, mask, eta)
        if isinstance(prepared, WriteReceipt):
            return prepared
        r, delta = prepared
        raw = self._array(raw_matrix, self.V.shape, "raw_matrix")
        if not np.isfinite(raw).all():
            return self._receipt(False, "nonfinite_writer", delta)
        with np.errstate(over="ignore", invalid="ignore"):
            h = np.linalg.norm(delta) * raw
            rr = r @ r
            null = h - np.outer(r, r @ h) / rr
            update = eta * (np.outer(r, delta) / rr + null)
            norm = np.linalg.norm(update)
        if not np.isfinite(update).all() or not np.isfinite(norm) or norm > max_update_norm:
            return self._receipt(False, "matrix_update_norm_exceeded", delta)
        if not np.allclose(update.T @ r, eta * delta, rtol=1e-9, atol=1e-10):
            return self._receipt(False, "inaccurate_source_projection", delta)
        return self._commit(delta, None, update)
