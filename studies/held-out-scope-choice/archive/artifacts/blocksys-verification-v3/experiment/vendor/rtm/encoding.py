"""Frozen cue plus revealed-source cue-mean context, with no label inputs."""

import numpy as np

from .schema import Partition, Role


class FixedEncoder:
    """Concatenate cue and last-source mean: cue_dim=32 yields d=64.

    This deliberately simple fixed context variant does not encode even source
    target values. The memory itself consumes eligible revealed source targets.
    """

    def __init__(self, cue_dim: int, context_limit: int = 16, version="fixed-cue-mean-v1"):
        if type(cue_dim) is not int or cue_dim < 1:
            raise ValueError("cue_dim must be a positive integer")
        if type(context_limit) is not int or not 0 <= context_limit <= 16:
            raise ValueError("context_limit must be an integer in [0, 16]")
        self.cue_dim, self.context_limit, self.version = cue_dim, context_limit, version
        self.output_dim = 2 * cue_dim

    def encode(
        self,
        cue,
        history=(),
        *,
        as_of: int,
        partitions=(Partition.TRAIN, Partition.DEV, Partition.GUARD),
    ):
        if type(as_of) is not int or as_of < 0:
            raise ValueError("as_of must be a nonnegative integer timestamp")
        cue = np.asarray(cue, dtype=np.float64)
        if cue.shape != (self.cue_dim,) or not np.isfinite(cue).all():
            raise ValueError("finite cue of declared dimension required")
        eligible = {}
        for event in history:
            if (
                event.role != Role.SOURCE_WRITE
                or event.partition == Partition.FINAL
                or event.partition not in partitions
                or event.available_at > as_of
            ):
                continue
            # Compare only immutable cue/reveal identity, never hidden targets/masks.
            identity = (event.cue, event.arrival_seq, event.available_at, event.partition)
            if event.identity in eligible and eligible[event.identity][0] != identity:
                raise ValueError("conflicting context source identity")
            eligible[event.identity] = (identity, event)
        events = sorted((item[1] for item in eligible.values()), key=lambda e: e.arrival_seq)
        selected = events[-self.context_limit :] if self.context_limit else []
        if any(len(e.cue) != self.cue_dim for e in selected):
            raise ValueError("context cue dimension mismatch")
        context = np.mean([e.cue for e in selected], axis=0) if selected else np.zeros(self.cue_dim)
        result = np.concatenate((cue, context))
        if not np.isfinite(result).all():
            raise ValueError("nonfinite encoded context")
        return result
