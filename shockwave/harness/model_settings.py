#!/usr/bin/env python3
"""Per-model Shockwave settings loader, validator, and engine model detector (Ted 2026-12-22 05:34 EST).

Reads and validates `shockwave_models.toml` beside Shockwave:
  - Enforces required `[[notes]]` (added, trap, do, source) globally and per model section.
  - Refuses `think <= 0` (Basalt reads 0 as unlimited, NOT thinking off).
  - Refuses `thinking = "off"` on models with `can_turn_thinking_off = false`.
  - Refuses unsupported `effort` words not in the model's `efforts` list.
  - Resolves loaded model name -> matched `[models.<name>]` merged over `[untested]`, or falls back
    cleanly to `[untested]` with nearest-effort mapping from engine `/v1/models` `supported_efforts`.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import os
import tomllib
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_SETTINGS_PATH = Path(__file__).resolve().parent / "shockwave_models.toml"
ROW_KEYS = {"thinking", "effort", "think", "turns"}
NOTE_KEYS = ("added", "trap", "do", "source")
EFFORT_RANK = ("minimal", "low", "medium", "high", "xhigh", "max")
REQUIRED_DIRECT_STAGES = ("multiple_choice", "other")
REQUIRED_CODING_STAGES = (
    "sorting",
    "planning",
    "first_turn",
    "small_task",
    "medium_task",
    "large_task",
    "watchers",
    "signoff_small",
    "signoff_medium",
    "signoff_large",
)
_SETTINGS_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}


class ModelSettingsError(ValueError):
    """Raised when shockwave_models.toml fails schema or safety validation."""


def _iter_rows(section: dict[str, Any]):
    for group in ("direct", "coding"):
        grp = section.get(group)
        if isinstance(grp, dict):
            for name, row in grp.items():
                if isinstance(row, dict):
                    yield f"{group}.{name}", row


def validate_settings_dict(cfg: dict[str, Any]) -> list[str]:
    """Validate parsed shockwave_models.toml dict; return list of error strings (empty = valid)."""
    bad: list[str] = []

    def _check_notes(where: str, section: dict[str, Any]) -> None:
        found = section.get("notes", [])
        if not found or not isinstance(found, list):
            bad.append(f"{where}: has no notes. Add at least one.")
            return
        for i, note in enumerate(found, 1):
            if not isinstance(note, dict):
                bad.append(f"{where}: note {i} is not a table.")
                continue
            for key in NOTE_KEYS:
                if not str(note.get(key, "")).strip():
                    bad.append(f"{where}: note {i} is missing '{key}'.")

    def _check_rows(where: str, section: dict[str, Any], efforts: list[str] | None = None, can_off: bool = True) -> None:
        for name, row in _iter_rows(section):
            for key in sorted(set(row) - ROW_KEYS):
                bad.append(f"{where} {name}: unknown setting '{key}'.")
            if "think" in row:
                if not isinstance(row["think"], int) or isinstance(row["think"], bool) or row["think"] <= 0:
                    bad.append(f"{where} {name}: think = {row['think']} means unlimited. Use thinking = \"off\".")
            if "turns" in row:
                if not isinstance(row["turns"], int) or isinstance(row["turns"], bool) or row["turns"] <= 0:
                    bad.append(f"{where} {name}: turns must be a positive integer.")
            if row.get("thinking", "on") not in ("on", "off"):
                bad.append(f"{where} {name}: thinking must be \"on\" or \"off\".")
            if row.get("thinking") == "off" and not can_off:
                bad.append(f"{where} {name}: this model cannot turn thinking off.")
            if efforts is not None and "effort" in row and row["effort"] not in efforts:
                bad.append(f"{where} {name}: '{row['effort']}' is not one of {efforts}.")

    def _check_limits(where: str, section: dict[str, Any]) -> None:
        lims = section.get("limits")
        if lims is None:
            return
        if not isinstance(lims, dict):
            bad.append(f"{where} limits: must be a table.")
            return
        for k, v in lims.items():
            if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
                bad.append(f"{where} limits.{k}: must be a positive integer (got {v!r}).")

    _check_notes("every model", cfg)
    if "untested" not in cfg or not isinstance(cfg["untested"], dict):
        bad.append("missing [untested] section.")
    else:
        _check_rows("[untested]", cfg["untested"])
        _check_limits("[untested]", cfg["untested"])
        u_dir = cfg["untested"].get("direct") if isinstance(cfg["untested"].get("direct"), dict) else {}
        u_cod = cfg["untested"].get("coding") if isinstance(cfg["untested"].get("coding"), dict) else {}
        for req_k in REQUIRED_DIRECT_STAGES:
            if req_k not in u_dir:
                bad.append(f"[untested] direct: missing required stage '{req_k}'.")
        for req_k in REQUIRED_CODING_STAGES:
            if req_k not in u_cod:
                bad.append(f"[untested] coding: missing required stage '{req_k}'.")

    models = cfg.get("models", {})
    if not isinstance(models, dict):
        bad.append("models must be a table.")
    else:
        for name, model in models.items():
            if not isinstance(model, dict):
                bad.append(f"{name}: model entry is not a table.")
                continue
            for key in ("status", "match", "efforts", "can_turn_thinking_off"):
                if key not in model:
                    bad.append(f"{name}: is missing '{key}'.")
            _check_notes(name, model)
            _check_rows(
                name,
                model,
                model.get("efforts", []) if isinstance(model.get("efforts"), list) else [],
                bool(model.get("can_turn_thinking_off", False)),
            )
            _check_limits(name, model)
    return bad


def load_settings_file(path: Path | None = None) -> dict[str, Any]:
    """Load and strictly validate shockwave_models.toml (mtime-cached to avoid repeated disk I/O)."""
    p = (Path(path) if path is not None else DEFAULT_SETTINGS_PATH).resolve()
    st = p.stat()
    cache_key = (str(p), st.st_mtime_ns, st.st_size)
    cached = _SETTINGS_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)
    with p.open("rb") as f:
        cfg = tomllib.load(f)
    problems = validate_settings_dict(cfg)
    if problems:
        raise ModelSettingsError("Invalid shockwave_models.toml:\n" + "\n".join(problems))
    _SETTINGS_CACHE[cache_key] = copy.deepcopy(cfg)
    return cfg


def _nearest_effort(desired: str, supported: list[str]) -> str | None:
    """Map a desired effort word to the nearest supported effort word (or None if model has no effort tiers)."""
    valid = [e for e in supported if e and e.lower() not in ("none", "off")]
    if not valid:
        return None
    if desired in valid:
        return desired
    d_idx = EFFORT_RANK.index(desired) if desired in EFFORT_RANK else 3
    best = min(
        valid,
        key=lambda e: (abs((EFFORT_RANK.index(e) if e in EFFORT_RANK else 3) - d_idx), valid.index(e)),
    )
    return best


@dataclass(frozen=True)
class StageSetting:
    thinking: str = "on"          # "on" | "off"
    effort: str | None = None     # model-valid effort word, or None when off / no efforts
    think: int | None = None      # positive reasoning_budget_tokens, or None when off
    turns: int | None = None      # optional stage turn cap


@dataclass
class ModelProfile:
    loaded_model: str
    profile_name: str             # matched section name or "untested"
    status: str
    is_untested: bool
    efforts: list[str]
    can_turn_thinking_off: bool
    direct: dict[str, StageSetting]
    coding: dict[str, StageSetting]
    limits: dict[str, int]
    notes: list[dict[str, Any]] = field(default_factory=list)
    adjustments: list[str] = field(default_factory=list)

    def get_stage(self, group: str, name: str) -> StageSetting:
        table = self.direct if group == "direct" else self.coding
        if name not in table:
            raise ModelSettingsError(
                f"Profile '{self.profile_name}' is missing required stage '{group}.{name}'."
            )
        return table[name]

    def request_kwargs(
        self,
        group: str,
        name: str,
        *,
        fallback_effort: str | None = None,
        temperature_when_off: float = 1.0,
    ) -> dict[str, Any]:
        """Build model-safe kwargs (reasoning_effort, reasoning_budget_tokens, enable_thinking, temperature)."""
        st = self.get_stage(group, name)
        kw: dict[str, Any] = {}
        if st.thinking == "off":
            if self.can_turn_thinking_off:
                kw["enable_thinking"] = False
                kw["temperature"] = temperature_when_off
                return kw
            # Safety net: never send off to a model that silently turns it into low
            low_eff = _nearest_effort("low", self.efforts)
            if low_eff:
                kw["reasoning_effort"] = low_eff
            kw["reasoning_budget_tokens"] = 64
            return kw
        eff = st.effort or fallback_effort
        if eff:
            mapped = _nearest_effort(eff, self.efforts) if self.efforts else None
            if mapped:
                kw["reasoning_effort"] = mapped
        if st.think and st.think > 0:
            kw["reasoning_budget_tokens"] = int(st.think)
        return kw

    def to_record(self) -> dict[str, Any]:
        """Compact serializable summary recorded in shockwave_trace.json / raw.jsonl."""
        return {
            "loaded_model": self.loaded_model,
            "profile_name": self.profile_name,
            "status": self.status,
            "is_untested": self.is_untested,
            "efforts": list(self.efforts),
            "can_turn_thinking_off": self.can_turn_thinking_off,
            "limits": dict(self.limits),
            "adjustments": list(self.adjustments),
        }


def resolve_model_profile(
    loaded_model: str,
    *,
    supported_efforts: list[str] | None = None,
    config_path: Path | None = None,
) -> ModelProfile:
    """Match loaded_model against shockwave_models.toml; fall back cleanly to [untested]."""
    cfg = load_settings_file(config_path)
    base_untested = copy.deepcopy(cfg["untested"])
    matched_name: str | None = None
    matched_sec: dict[str, Any] | None = None

    norm_loaded = (loaded_model or "").strip()
    if norm_loaded:
        for name, sec in (cfg.get("models") or {}).items():
            pat = str(sec.get("match") or "").strip()
            if pat and (
                fnmatch.fnmatch(norm_loaded.lower(), pat.lower())
                or fnmatch.fnmatch(norm_loaded.lower().replace(" ", "-"), pat.lower())
            ):
                matched_name = name
                matched_sec = sec
                break

    adjustments: list[str] = []
    if matched_sec is not None and matched_name is not None:
        is_untested = str(matched_sec.get("status", "")).lower().startswith("untested")
        profile_name = matched_name
        status = str(matched_sec.get("status") or "")
        efforts = list(matched_sec.get("efforts") or [])
        can_off = bool(matched_sec.get("can_turn_thinking_off", False))
        merged_direct = copy.deepcopy(base_untested.get("direct") or {})
        merged_coding = copy.deepcopy(base_untested.get("coding") or {})
        merged_limits = dict(base_untested.get("limits") or {})
        for k, v in (matched_sec.get("direct") or {}).items():
            merged_direct[k] = dict(merged_direct.get(k) or {}, **v)
        for k, v in (matched_sec.get("coding") or {}).items():
            merged_coding[k] = dict(merged_coding.get(k) or {}, **v)
        for k, v in (matched_sec.get("limits") or {}).items():
            merged_limits[k] = v
        notes = list(matched_sec.get("notes") or [])
    else:
        is_untested = True
        profile_name = "untested"
        status = str(base_untested.get("status") or "untested")
        if supported_efforts is not None:
            can_off = any(str(e).lower() in ("none", "off") for e in supported_efforts)
            efforts = [str(e) for e in supported_efforts if str(e).lower() not in ("none", "off")]
        else:
            can_off = False
            efforts = ["low", "high"]
            adjustments.append("engine supported_efforts unavailable; using conservative [low, high], can_off=False")
        merged_direct = copy.deepcopy(base_untested.get("direct") or {})
        merged_coding = copy.deepcopy(base_untested.get("coding") or {})
        merged_limits = dict(base_untested.get("limits") or {})
        notes = list(cfg.get("notes") or [])

    def _build_stage(label: str, raw: dict[str, Any]) -> StageSetting:
        thinking = str(raw.get("thinking", "on"))
        effort = raw.get("effort")
        think = raw.get("think")
        turns = raw.get("turns")
        if thinking == "off" and not can_off:
            # Inherited from [untested] (e.g. coding.sorting) on a model without an off switch
            low_eff = _nearest_effort("low", efforts)
            adjustments.append(f"{label}: thinking='off' unsupported -> on, effort={low_eff}, think=64")
            thinking = "on"
            effort = low_eff
            think = 64
        elif thinking == "on" and effort is not None:
            if not efforts:
                adjustments.append(f"{label}: effort='{effort}' dropped (model has no effort tiers)")
                effort = None
            elif effort not in efforts:
                mapped = _nearest_effort(str(effort), efforts)
                adjustments.append(f"{label}: effort='{effort}' -> nearest supported '{mapped}'")
                effort = mapped
        return StageSetting(
            thinking=thinking,
            effort=str(effort) if effort else None,
            think=int(think) if think is not None else None,
            turns=int(turns) if turns is not None else None,
        )

    direct_out = {k: _build_stage(f"direct.{k}", v) for k, v in merged_direct.items()}
    coding_out = {k: _build_stage(f"coding.{k}", v) for k, v in merged_coding.items()}
    limits_out = {k: int(v) for k, v in merged_limits.items()}
    return ModelProfile(
        loaded_model=norm_loaded or "unknown",
        profile_name=profile_name,
        status=status,
        is_untested=is_untested,
        efforts=efforts,
        can_turn_thinking_off=can_off,
        direct=direct_out,
        coding=coding_out,
        limits=limits_out,
        notes=notes,
        adjustments=adjustments,
    )


def _http_get_json(url: str, timeout: float = 3.0) -> dict[str, Any] | None:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def detect_loaded_model(
    base_url: str,
    *,
    engine_url: str | None = None,
    timeout: float = 3.0,
) -> tuple[str, list[str] | None]:
    """Detect the true loaded model ID and engine-reported supported_efforts.

    Checks router `/v1/models` first (when router passes through the backend model), then falls back
    to the companion Basalt engine on `:8091` (`/v1/models` + `/props`).
    """
    candidates: list[str] = []
    if engine_url:
        candidates.append(engine_url.rstrip("/"))
    # Router URL first if it exposes a non-alias loaded_model field, then companion :8091 engine
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    scheme = parsed.scheme or "http"
    if base_url.rstrip("/") not in candidates:
        candidates.insert(0, base_url.rstrip("/"))
    eng_fallback = f"{scheme}://{host}:8091"
    if eng_fallback not in candidates:
        candidates.append(eng_fallback)

    # 1. Check /props FIRST (Cal #21256: :8001/props returns {"model_alias": "...", "reasoning": {"supported_efforts": [...]}})
    for url in candidates:
        props = _http_get_json(f"{url}/props", timeout=timeout)
        if isinstance(props, dict) and props.get("model_alias"):
            effs = None
            if isinstance(props.get("reasoning"), dict):
                effs = props["reasoning"].get("supported_efforts")
            return str(props["model_alias"]), list(effs) if isinstance(effs, list) else None

    # 2. Check /v1/models on each candidate for a real backend model (non-router-alias)
    for url in candidates:
        data = _http_get_json(f"{url}/v1/models", timeout=timeout)
        if not isinstance(data, dict):
            continue
        if data.get("loaded_model"):
            effs = None
            if isinstance(data.get("reasoning"), dict):
                effs = data["reasoning"].get("supported_efforts")
            return str(data["loaded_model"]), list(effs) if isinstance(effs, list) else None
        router_alias = (os.environ.get("QWEN4_MODEL_ALIAS") or "qwen4-35b-a3b").strip()
        for entry in (data.get("data") or []):
            if not isinstance(entry, dict):
                continue
            mid = str(entry.get("id") or "").strip()
            owned = str(entry.get("owned_by") or "").lower()
            if not mid:
                continue
            is_router_alias = (
                mid == router_alias
                or mid.startswith(f"{router_alias}-")
                or mid == "qwen4-35b-a3b"
                or mid.startswith("qwen4-35b-a3b-")
            )
            if owned == "basalt" or not is_router_alias:
                effs = None
                if isinstance(entry.get("reasoning"), dict):
                    effs = entry["reasoning"].get("supported_efforts")
                return mid, list(effs) if isinstance(effs, list) else None

    return "", None


def detect_max_context(
    base_url: str,
    *,
    engine_url: str | None = None,
    timeout: float = 3.0,
) -> int | None:
    """Detect the active backend's live max_context (tokens) from /v1/models or :8091/health."""
    candidates: list[str] = []
    if engine_url:
        candidates.append(engine_url.rstrip("/"))
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    scheme = parsed.scheme or "http"
    if base_url.rstrip("/") not in candidates:
        candidates.insert(0, base_url.rstrip("/"))
    eng_fallback = f"{scheme}://{host}:8091"
    if eng_fallback not in candidates:
        candidates.append(eng_fallback)

    for url in candidates:
        data = _http_get_json(f"{url}/v1/models", timeout=timeout)
        if isinstance(data, dict):
            for entry in (data.get("data") or []):
                if not isinstance(entry, dict):
                    continue
                for k in ("context_length", "max_model_len", "max_context"):
                    v = entry.get(k)
                    if isinstance(v, int) and not isinstance(v, bool) and v > 0:
                        return v
        health = _http_get_json(f"{url}/health", timeout=timeout)
        if isinstance(health, dict):
            v = health.get("max_context")
            if isinstance(v, int) and not isinstance(v, bool) and v > 0:
                return v
    return None


def load_active_profile(
    base_url: str,
    *,
    engine_url: str | None = None,
    config_path: Path | None = None,
) -> ModelProfile:
    """Detect the currently loaded model on base_url/engine_url and resolve its validated ModelProfile."""
    mid, effs = detect_loaded_model(base_url, engine_url=engine_url)
    return resolve_model_profile(mid, supported_efforts=effs, config_path=config_path)


if __name__ == "__main__":
    import argparse
    import sys

    ap = argparse.ArgumentParser(description="Validate shockwave_models.toml or dry-run resolve a model name.")
    ap.add_argument("path", nargs="?", default=None, help="Optional path to shockwave_models.toml")
    ap.add_argument("--resolve", default="", help="Dry-run resolve a model alias and print its merged profile JSON")
    args = ap.parse_args()
    target = Path(args.path) if args.path else DEFAULT_SETTINGS_PATH
    try:
        cfg = load_settings_file(target)
        if args.resolve:
            prof = resolve_model_profile(args.resolve, config_path=target)
            print(json.dumps(prof.to_record(), indent=2))
        else:
            print(f"OK ({len(cfg.get('models', {}))} models validated in {target.name})")
    except ModelSettingsError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
