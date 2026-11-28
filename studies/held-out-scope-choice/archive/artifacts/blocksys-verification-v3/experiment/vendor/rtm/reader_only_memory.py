"""Authenticated reader-only deployment of the unchanged bounded controller.

There is no parent-checkpoint loader, converter, learned writer or combiner here.
The serving loader accepts only pinned minimal artifact bytes. The four original
reader tensors and all controller arithmetic are preserved without compilation.
"""
from __future__ import annotations

import hashlib
import json
import sys

import torch
from torch import nn

from .bounded_memory import (BoundedMemory, MemoryRefusal, canonical,
                             MAX_CAPSULES, QUERY_READ_CAP, UPDATE_READ_CAP)

PROFILE = "reader-only64-minnorm-v1"
ARTIFACT_SCHEMA = "rtm-reader-only-artifact-v1"
CONVERTER = "rtm-reader-extract-v1"
PARAMETER_COUNT = 8836
PARAMETER_BYTES = 35344
MAX_MANIFEST_BYTES = 2048
TENSOR_LAYOUT = (
    ("0.bias", (128,), 0, 512),
    ("0.weight", (128, 64), 512, 32768),
    ("2.bias", (4,), 33280, 16),
    ("2.weight", (4, 128), 33296, 2048),
)


def reader_configuration():
    return {"capacity": 4, "feature_dim": 64, "output_dim": 8, "hidden_width": 128,
            "reader_feature_mode": "cue_only64", "reader_squared_norm_min": 1e-8}


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _digest(value):
    return (type(value) is str and len(value) == 64
            and all(character in "0123456789abcdef" for character in value))


def build_reader_manifest(*, payload, seed, parent_checkpoint_sha256,
                          parent_fit_plan_sha256, parent_model_sha256):
    """Format supplied minimal bytes/lineage; never access a model or filesystem."""
    if type(payload) is not bytes or len(payload) != PARAMETER_BYTES:
        raise MemoryRefusal("reader_payload_size")
    if type(seed) is not int or seed not in (11, 23, 37, 53, 71):
        raise MemoryRefusal("reader_seed")
    if not all(_digest(value) for value in
               (parent_checkpoint_sha256, parent_fit_plan_sha256, parent_model_sha256)):
        raise MemoryRefusal("reader_lineage")
    result = {"schema_id": ARTIFACT_SCHEMA, "profile": PROFILE, "converter_id": CONVERTER,
              "seed": seed, "parameter_count": PARAMETER_COUNT,
              "parameter_bytes": PARAMETER_BYTES, "payload_sha256": _sha(payload),
              "dtype": "float32", "byte_order": "little",
              "reader_config": reader_configuration(),
              "parent_checkpoint_sha256": parent_checkpoint_sha256,
              "parent_fit_plan_sha256": parent_fit_plan_sha256,
              "parent_model_sha256": parent_model_sha256,
              "tensors": [{"name": name, "shape": list(shape), "offset": offset,
                           "bytes": size, "sha256": _sha(payload[offset:offset + size])}
                          for name, shape, offset, size in TENSOR_LAYOUT]}
    raw = canonical(result)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise MemoryRefusal("reader_manifest_size")
    return raw


def _manifest(raw, expected_sha256):
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_MANIFEST_BYTES
            or not _digest(expected_sha256) or _sha(raw) != expected_sha256):
        raise MemoryRefusal("reader_manifest_digest")
    try:
        value = json.loads(raw)
        expected_keys = {"schema_id", "profile", "converter_id", "seed", "parameter_count",
            "parameter_bytes", "payload_sha256", "dtype", "byte_order", "reader_config",
            "parent_checkpoint_sha256", "parent_fit_plan_sha256", "parent_model_sha256", "tensors"}
        if (type(value) is not dict or set(value) != expected_keys or canonical(value) != raw
                or value["schema_id"] != ARTIFACT_SCHEMA or value["profile"] != PROFILE
                or value["converter_id"] != CONVERTER
                or type(value["seed"]) is not int or value["seed"] not in (11, 23, 37, 53, 71)
                or type(value["parameter_count"]) is not int or value["parameter_count"] != PARAMETER_COUNT
                or type(value["parameter_bytes"]) is not int or value["parameter_bytes"] != PARAMETER_BYTES
                or value["dtype"] != "float32" or value["byte_order"] != "little"
                or canonical(value["reader_config"]) != canonical(reader_configuration())
                or type(value["tensors"]) is not list or len(value["tensors"]) != 4):
            raise MemoryRefusal("reader_manifest_schema")
        for field in ("payload_sha256", "parent_checkpoint_sha256", "parent_fit_plan_sha256", "parent_model_sha256"):
            if not _digest(value[field]):
                raise MemoryRefusal("reader_manifest_lineage")
        for record, (name, shape, offset, size) in zip(value["tensors"], TENSOR_LAYOUT, strict=True):
            wanted = {"name": name, "shape": list(shape), "offset": offset, "bytes": size}
            if (type(record) is not dict or set(record) != {*wanted, "sha256"}
                    or canonical({key: record[key] for key in wanted}) != canonical(wanted)
                    or not _digest(record["sha256"])):
                raise MemoryRefusal("reader_tensor_layout")
        return value
    except MemoryRefusal:
        raise
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise MemoryRefusal("reader_manifest_schema") from error


def _finite(value, name):
    if not torch.is_floating_point(value) or not bool(torch.isfinite(value).all()):
        raise ValueError(f"{name} must be a finite floating tensor")


class ReaderOnlyAddress(nn.Module):
    """Exactly the original cue_only64 address/read path; no write network."""
    def __init__(self):
        super().__init__()
        for name, value in reader_configuration().items():
            setattr(self, name, value)
        self.reader = nn.Sequential(nn.Linear(64, 128), nn.ReLU(), nn.Linear(128, 4))

    def address(self, features):
        if self.reader_feature_mode != "cue_only64" or self.feature_dim != 64:
            raise ValueError("invalid reader feature mode")
        if features.shape != (self.feature_dim,):
            raise ValueError("feature shape mismatch")
        _finite(features, "features")
        features = torch.cat((features[:32], torch.zeros_like(features[32:])))
        raw = self.reader(features)
        _finite(raw, "raw reader")
        norm_squared = raw.square().sum()
        _finite(norm_squared, "raw reader squared norm")
        if not bool(norm_squared > self.reader_squared_norm_min):
            raise ValueError("invalid raw reader norm; abstain")
        return raw / torch.sqrt(norm_squared)

    def read(self, state, features):
        if state.shape != (self.capacity, self.output_dim):
            raise ValueError("state shape mismatch")
        _finite(state, "state")
        return self.address(features) @ state


class ReaderOnlyModel(nn.Module):
    """Four reader parameters plus a pinned immutable manifest, nothing else."""
    def __init__(self, *, manifest, expected_manifest_sha256):
        super().__init__()
        _manifest(manifest, expected_manifest_sha256)
        self._manifest_bytes = manifest
        self._manifest_sha256 = expected_manifest_sha256
        self.writer = ReaderOnlyAddress()


_MODULE_ATTRIBUTES = frozenset((
    "training", "_parameters", "_buffers", "_non_persistent_buffers_set", "_backward_pre_hooks",
    "_backward_hooks", "_is_full_backward_hook", "_forward_hooks", "_forward_hooks_with_kwargs",
    "_forward_hooks_always_called", "_forward_pre_hooks", "_forward_pre_hooks_with_kwargs",
    "_state_dict_hooks", "_state_dict_pre_hooks", "_load_state_dict_pre_hooks",
    "_load_state_dict_post_hooks", "_modules",
))


def reader_parameter_record(model):
    """Validate exact minimal ownership, frozen identity, lineage and four tensors."""
    if type(model) is not ReaderOnlyModel:
        raise MemoryRefusal("reader_only_model_required")
    if (set(model._modules) != {"writer"} or type(model.writer) is not ReaderOnlyAddress
            or set(model.writer._modules) != {"reader"} or type(model.writer.reader) is not nn.Sequential
            or list(model.writer.reader._modules) != ["0", "1", "2"]
            or tuple(type(layer) for layer in model.writer.reader) != (nn.Linear, nn.ReLU, nn.Linear)):
        raise MemoryRefusal("reader_topology")
    if [name for name, _ in model.named_modules()] != [
            "", "writer", "writer.reader", "writer.reader.0", "writer.reader.1", "writer.reader.2"]:
        raise MemoryRefusal("reader_extra_modules")
    manifest = _manifest(getattr(model, "_manifest_bytes", None), getattr(model, "_manifest_sha256", None))
    if canonical({key: getattr(model.writer, key, None) for key in reader_configuration()}) != canonical(reader_configuration()):
        raise MemoryRefusal("reader_configuration")
    for module in model.modules():
        extra = set()
        if type(module) is ReaderOnlyModel:
            extra = {"_manifest_bytes", "_manifest_sha256"}
        elif type(module) is ReaderOnlyAddress:
            extra = set(reader_configuration())
        elif type(module) is nn.Linear:
            extra = {"in_features", "out_features"}
        elif type(module) is nn.ReLU:
            extra = {"inplace"}
        if set(vars(module)) - (_MODULE_ATTRIBUTES | extra):
            raise MemoryRefusal("reader_extra_state")
        if module.training or module._buffers or module._non_persistent_buffers_set:
            raise MemoryRefusal("reader_not_frozen")
        if set(module._parameters) != ({"weight", "bias"} if type(module) is nn.Linear else set()):
            raise MemoryRefusal("reader_extra_parameters")
        if any(bool(value) for name, value in vars(module).items() if "hook" in name):
            raise MemoryRefusal("reader_hooks")
    if (getattr(model.writer.reader[0], "in_features", None) != 64
            or getattr(model.writer.reader[0], "out_features", None) != 128
            or getattr(model.writer.reader[2], "in_features", None) != 128
            or getattr(model.writer.reader[2], "out_features", None) != 4
            or getattr(model.writer.reader[1], "inplace", None) is not False):
        raise MemoryRefusal("reader_layer_configuration")
    parameters = dict(model.named_parameters())
    if set(parameters) != {"writer.reader." + row[0] for row in TENSOR_LAYOUT}:
        raise MemoryRefusal("reader_extra_parameters")
    payload_digest = hashlib.sha256()
    count = size = 0
    for record, (name, shape, _, expected_size) in zip(manifest["tensors"], TENSOR_LAYOUT, strict=True):
        tensor = parameters["writer.reader." + name]
        if (tuple(tensor.shape) != shape or tensor.device.type != "cpu" or tensor.dtype != torch.float32
                or tensor.requires_grad or tensor.grad is not None or not tensor.is_contiguous()
                or tensor.storage_offset() != 0
                or tensor.untyped_storage().nbytes() != tensor.numel() * tensor.element_size()
                or not bool(torch.isfinite(tensor).all())):
            raise MemoryRefusal("reader_tensor_state")
        raw = tensor.detach().numpy().tobytes()
        if len(raw) != expected_size or _sha(raw) != record["sha256"]:
            raise MemoryRefusal("reader_tensor_changed")
        payload_digest.update(raw)
        count += tensor.numel()
        size += len(raw)
    if (count != PARAMETER_COUNT or size != PARAMETER_BYTES
            or payload_digest.hexdigest() != manifest["payload_sha256"]):
        raise MemoryRefusal("reader_payload_changed")
    identity = {"profile": PROFILE, "reader_config": reader_configuration(),
                "manifest_sha256": model._manifest_sha256, "payload_sha256": manifest["payload_sha256"]}
    return {"parameter_count": count, "parameter_bytes": size, "buffer_bytes": 0,
            "sha256": _sha(canonical(identity)), "profile": PROFILE,
            "manifest_sha256": model._manifest_sha256,
            "payload_sha256": manifest["payload_sha256"],
            "deployment_metadata_bytes": len(model._manifest_bytes)}


def load_reader_bytes(*, manifest, payload, expected_manifest_sha256, expected_payload_sha256):
    """Load authenticated minimal bytes only; caller discards its input buffers."""
    descriptor = _manifest(manifest, expected_manifest_sha256)
    if (sys.byteorder != "little" or type(payload) is not bytes or len(payload) != PARAMETER_BYTES
            or not _digest(expected_payload_sha256) or _sha(payload) != expected_payload_sha256
            or descriptor["payload_sha256"] != expected_payload_sha256):
        raise MemoryRefusal("reader_payload_digest")
    for record, (_, _, offset, size) in zip(descriptor["tensors"], TENSOR_LAYOUT, strict=True):
        if _sha(payload[offset:offset + size]) != record["sha256"]:
            raise MemoryRefusal("reader_tensor_digest")
    result = ReaderOnlyModel(manifest=manifest, expected_manifest_sha256=expected_manifest_sha256)
    parameters = dict(result.writer.reader.named_parameters())
    with torch.no_grad():
        for name, shape, offset, size in TENSOR_LAYOUT:
            # Each temporary byte buffer/tensor is discarded, never retained as
            # a second weight array or as a serving-side parent checkpoint.
            temporary = torch.frombuffer(bytearray(payload[offset:offset + size]), dtype=torch.float32).reshape(shape)
            if not bool(torch.isfinite(temporary).all()):
                raise MemoryRefusal("reader_nonfinite_payload")
            parameters[name].copy_(temporary)
            del temporary
    result.eval()
    for tensor in result.parameters():
        tensor.requires_grad_(False)
    reader_parameter_record(result)
    return result


class ReaderOnlyBoundedMemory(BoundedMemory):
    """Unchanged min-norm controller with a distinct minimal deployment identity."""
    def __init__(self, *, backend="min_norm", max_bytes, model, replay="selective",
                 max_capsules=MAX_CAPSULES, query_read_limit=QUERY_READ_CAP,
                 update_read_limit=UPDATE_READ_CAP):
        if backend != "min_norm":
            raise MemoryRefusal("reader_only_min_norm_required")
        super().__init__(backend=backend, max_bytes=max_bytes, model=model, replay=replay,
                         max_capsules=max_capsules, query_read_limit=query_read_limit,
                         update_read_limit=update_read_limit)

    def _parameter_record(self):
        return reader_parameter_record(self._model)

    def _configuration(self):
        return {**super()._configuration(), "deployment_profile": PROFILE}

    def _size(self, image, capsules):
        return super()._size(image, capsules) + self._model_record["deployment_metadata_bytes"]

    def _verify(self, meter):
        meter.charge(self._model_record["deployment_metadata_bytes"], "deployment_manifest_verification")
        super()._verify(meter)

