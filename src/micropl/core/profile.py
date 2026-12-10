"""
Experiment profile persistence: serialization, validation, and safe hardware config merging.
"""

from __future__ import annotations

import copy
import datetime
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import yaml  # type: ignore[import-untyped]

from .. import __version__
from ..hardware.manager import HardwareManager

logger = logging.getLogger(__name__)

PROFILE_SCHEMA_VERSION = 1
DEFAULT_PROFILES_DIR = Path.home() / ".micropl" / "profiles"
SUPPORTED_EXTENSIONS = (".yaml", ".yml", ".json")


@dataclass(frozen=True)
class HardwareConflict:
    """Describes a currently connected instrument affected by a loaded profile."""

    instrument_id: str
    name: str
    kind: str  # "camera" | "monochromator" | "accessory"
    reason: str


def sanitize_profile_name(name: str) -> str:
    """Sanitize a user-supplied profile name into a safe filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name.strip())
    cleaned = cleaned.strip(". ")
    if not cleaned:
        raise ValueError("Profile name cannot be empty.")
    return cleaned


def _normalize_value(value: Any) -> Any:
    """Normalize config values for fair identity comparisons across YAML/UI types."""
    if value is None:
        return None
    if isinstance(value, (bool, int, float)):
        return value
    return str(value).strip()


def _cfg_map(items: Any) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    if not isinstance(items, list):
        return result
    for entry in items:
        if isinstance(entry, dict) and entry.get("id"):
            result[str(entry["id"])] = entry
    return result


class ProfileManager:
    """Manage saving, loading, listing, and applying MicroPL experiment profiles."""

    def __init__(self, profiles_dir: Optional[Union[str, Path]] = None) -> None:
        self.profiles_dir = Path(profiles_dir) if profiles_dir is not None else DEFAULT_PROFILES_DIR

    def ensure_profiles_dir(self) -> Path:
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        return self.profiles_dir

    def list_profiles(self) -> List[Path]:
        """Return saved profile paths sorted by stem."""
        if not self.profiles_dir.exists():
            return []
        files = [
            p
            for p in self.profiles_dir.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        ]
        return sorted(files, key=lambda p: p.stem.lower())

    def get_profile_path(self, name: str, extension: str = ".yaml") -> Path:
        safe_stem = sanitize_profile_name(name)
        ext = extension if extension.startswith(".") else f".{extension}"
        if ext.lower() not in SUPPORTED_EXTENSIONS:
            ext = ".yaml"
        return self.profiles_dir / f"{safe_stem}{ext}"

    def save_file(self, filepath: Union[str, Path], profile_data: Dict[str, Any]) -> Path:
        """Write ``profile_data`` cleanly to YAML or JSON based on file extension."""
        path = Path(filepath)
        if not path.suffix:
            path = path.with_suffix(".yaml")
        path.parent.mkdir(parents=True, exist_ok=True)

        payload = copy.deepcopy(profile_data)
        payload.setdefault("profile_version", PROFILE_SCHEMA_VERSION)
        payload["app_version"] = __version__
        payload["saved_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        payload.setdefault("name", path.stem)

        if path.suffix.lower() == ".json":
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=4, ensure_ascii=False)
        else:
            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(payload, f, sort_keys=False, allow_unicode=True, default_flow_style=False)

        logger.info(f"Profile saved to {path}")
        return path

    def load_file(self, filepath: Union[str, Path]) -> Dict[str, Any]:
        """Load and validate a profile dictionary from YAML or JSON."""
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Profile file not found: {path}")

        with open(path, "r", encoding="utf-8") as f:
            if path.suffix.lower() == ".json":
                loaded = json.load(f)
            else:
                loaded = yaml.safe_load(f)

        if not isinstance(loaded, dict):
            raise ValueError(f"Invalid profile format in {path}: expected top-level mapping.")
        return loaded

    def save_named_profile(self, name: str, profile_data: Dict[str, Any]) -> Path:
        """Save a named profile inside ``self.profiles_dir``."""
        self.ensure_profiles_dir()
        path = self.get_profile_path(name)
        payload = copy.deepcopy(profile_data)
        payload["name"] = sanitize_profile_name(name)
        return self.save_file(path, payload)

    def delete_named_profile(self, filepath: Union[str, Path]) -> bool:
        """Delete a profile file if it exists."""
        path = Path(filepath)
        if path.exists() and path.is_file():
            path.unlink()
            logger.info(f"Deleted profile: {path}")
            return True
        return False

    @staticmethod
    def build_profile_payload(
        hw: HardwareManager,
        live_view_state: Optional[Dict[str, Any]] = None,
        accessories_ui_state: Optional[Dict[str, Any]] = None,
        automation_state: Optional[Dict[str, Any]] = None,
        profile_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Build a complete JSON/YAML-serializable snapshot of hardware, calibration, and UI state."""
        hw_block = copy.deepcopy(hw.config.get("hardware", {}))
        hw_block["active_camera_id"] = hw.active_camera_id
        hw_block["active_monochromator_id"] = hw.active_monochromator_id

        payload: Dict[str, Any] = {
            "profile_version": PROFILE_SCHEMA_VERSION,
            "app_version": __version__,
            "saved_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "hardware": hw_block,
            "acquisition": copy.deepcopy(hw.config.get("acquisition", {})),
            "paths": copy.deepcopy(hw.config.get("paths", {})),
            "calibration": {
                "pixel_deviation": float(hw.pixel_deviation),
                "polarizer_points": copy.deepcopy(hw.polarizer_calibration.points),
            },
        }
        if profile_name:
            payload["name"] = profile_name
        if live_view_state is not None:
            payload["live_view"] = copy.deepcopy(live_view_state)
        if accessories_ui_state is not None:
            payload["accessories_ui"] = copy.deepcopy(accessories_ui_state)
        if automation_state is not None:
            payload["automation"] = copy.deepcopy(automation_state)
        return payload

    @staticmethod
    def _connection_signature(kind: str, cfg: Dict[str, Any]) -> Tuple[Any, ...]:
        if kind == "camera":
            return (
                _normalize_value(cfg.get("driver", "andor_camera")),
                _normalize_value(cfg.get("serial_number")),
                _normalize_value(cfg.get("camera_index")),
            )
        if kind == "monochromator":
            return (
                _normalize_value(cfg.get("driver")),
                _normalize_value(cfg.get("port")),
                _normalize_value(cfg.get("unique_id")),
            )
        return (
            _normalize_value(cfg.get("driver")),
            _normalize_value(cfg.get("serial_number")),
            _normalize_value(cfg.get("port")),
            _normalize_value(cfg.get("scale")),
            _normalize_value(cfg.get("kinesis_path")),
        )

    @classmethod
    def detect_hardware_conflicts(
        cls,
        hw: HardwareManager,
        profile_data: Dict[str, Any],
    ) -> List[HardwareConflict]:
        """
        Inspect currently connected hardware and report any device that would be
        disabled, removed, or reconfigured incompatibly by ``profile_data``.
        Matching connected devices do NOT raise conflicts and remain alive.
        """
        new_hw = profile_data.get("hardware")
        if not isinstance(new_hw, dict):
            return []

        old_hw = hw.config.get("hardware", {})
        conflicts: List[HardwareConflict] = []

        checks: List[Tuple[str, Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]] = [
            (
                "camera",
                hw.cameras,
                _cfg_map(old_hw.get("cameras", [])),
                _cfg_map(new_hw.get("cameras", [])),
            ),
            (
                "monochromator",
                hw.monochromators,
                _cfg_map(old_hw.get("monochromators", [])),
                _cfg_map(new_hw.get("monochromators", [])),
            ),
            (
                "accessory",
                {
                    k: v
                    for k, v in hw.instruments.items()
                    if k not in hw.cameras and k not in hw.monochromators
                },
                _cfg_map(old_hw.get("accessories", [])),
                _cfg_map(new_hw.get("accessories", [])),
            ),
        ]

        for kind, instances, old_map, new_map in checks:
            for inst_id, inst in instances.items():
                try:
                    is_conn = bool(inst and inst.is_connected())
                except Exception:
                    is_conn = False
                if not is_conn:
                    continue

                old_cfg = old_map.get(inst_id, {})
                new_cfg = new_map.get(inst_id)
                display_name = str((new_cfg or old_cfg).get("name", inst_id))

                if new_cfg is None:
                    conflicts.append(
                        HardwareConflict(inst_id, display_name, kind, "removed from profile configuration")
                    )
                    continue
                if not new_cfg.get("enabled", False):
                    conflicts.append(
                        HardwareConflict(inst_id, display_name, kind, "disabled in profile configuration")
                    )
                    continue

                if cls._connection_signature(kind, old_cfg) != cls._connection_signature(kind, new_cfg):
                    conflicts.append(
                        HardwareConflict(inst_id, display_name, kind, "driver or connection address changed")
                    )

        return conflicts

    @classmethod
    def apply_hardware_config(
        cls,
        hw: HardwareManager,
        profile_data: Dict[str, Any],
        disconnect_conflicts: bool = True,
    ) -> List[str]:
        """
        Apply ``hardware``, ``acquisition``, and ``paths`` sections from ``profile_data``
        into ``hw.config`` while keeping matching connected devices alive.

        Returns IDs of instruments that were disconnected because of conflicts.
        """
        disconnected_ids: List[str] = []
        new_hw = profile_data.get("hardware")
        old_hw = hw.config.get("hardware", {})

        if isinstance(new_hw, dict):
            old_cams = _cfg_map(old_hw.get("cameras", []))
            new_cams = _cfg_map(new_hw.get("cameras", []))
            old_monos = _cfg_map(old_hw.get("monochromators", []))
            new_monos = _cfg_map(new_hw.get("monochromators", []))
            old_accs = _cfg_map(old_hw.get("accessories", []))
            new_accs = _cfg_map(new_hw.get("accessories", []))

            if disconnect_conflicts:
                for conflict in cls.detect_hardware_conflicts(hw, profile_data):
                    inst = hw.instruments.get(conflict.instrument_id)
                    if inst is not None:
                        try:
                            inst.disconnect()
                        except Exception as e:
                            logger.warning(f"Error disconnecting conflicting {conflict.instrument_id}: {e}")
                    hw.instruments.pop(conflict.instrument_id, None)
                    hw.cameras.pop(conflict.instrument_id, None)
                    hw.monochromators.pop(conflict.instrument_id, None)
                    disconnected_ids.append(conflict.instrument_id)

            # Drop any disconnected stale instances whose connection signature changed
            for kind, old_map, new_map, registry in (
                ("camera", old_cams, new_cams, hw.cameras),
                ("monochromator", old_monos, new_monos, hw.monochromators),
                ("accessory", old_accs, new_accs, hw.instruments),
            ):
                for inst_id in list(registry.keys()):
                    if kind == "accessory" and (inst_id in hw.cameras or inst_id in hw.monochromators):
                        continue
                    inst = registry.get(inst_id)
                    try:
                        if inst and inst.is_connected():
                            continue
                    except Exception:
                        pass
                    old_cfg = old_map.get(inst_id, {})
                    new_cfg = new_map.get(inst_id)
                    if (
                        new_cfg is None
                        or not new_cfg.get("enabled", False)
                        or cls._connection_signature(kind, old_cfg) != cls._connection_signature(kind, new_cfg)
                    ):
                        registry.pop(inst_id, None)
                        hw.instruments.pop(inst_id, None)

            hw_copy = copy.deepcopy(new_hw)
            target_cam_id = hw_copy.pop("active_camera_id", None)
            target_mono_id = hw_copy.pop("active_monochromator_id", None)
            hw.config["hardware"] = hw_copy

            # Restore or resolve active camera & monochromator IDs
            enabled_cam_ids = [str(c["id"]) for c in hw_copy.get("cameras", []) if c.get("enabled", False)]
            if target_cam_id and str(target_cam_id) in enabled_cam_ids:
                hw.active_camera_id = str(target_cam_id)
            else:
                hw.active_camera_id = hw._get_default_active_camera_id()

            enabled_mono_ids = [str(m["id"]) for m in hw_copy.get("monochromators", []) if m.get("enabled", False)]
            if target_mono_id and str(target_mono_id) in enabled_mono_ids:
                hw.active_monochromator_id = str(target_mono_id)
            else:
                hw.active_monochromator_id = hw._get_default_active_monochromator_id()

        if isinstance(profile_data.get("acquisition"), dict):
            hw.config["acquisition"] = copy.deepcopy(profile_data["acquisition"])
        if isinstance(profile_data.get("paths"), dict):
            hw.config["paths"] = copy.deepcopy(profile_data["paths"])

        hw.sync_calibration_with_hardware()
        return disconnected_ids
