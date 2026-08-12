"""Holographic Display skill — universal spatial display system for future hardware.

Manages a virtual holographic display interface that can:
  - Render 3D data visualizations, schematics, and blueprints
  - Project interactive UI elements in 3D space
  - Display multi-pane dashboards (system, security, comms, research)
  - Show device/sensor data as spatial overlays
  - Present AR-style contextual information

Currently renders to:
  1. WebSocket clients (browser-based 3D renderer via Three.js/WebXR)
  2. Qt GUI holographic pane (2D projection of holographic layout)
  3. Future: AR glasses, volumetric displays, spatial computing devices

Env vars:
  JARVIS_HOLO_ENABLED  — true to activate holographic subsystem
  JARVIS_HOLO_PORT     — WebSocket port for 3D clients (default 8780)
  JARVIS_HOLO_RENDERER — webgl|webxr|qt|spatial (default webgl)
"""
import json
import logging
import time
import uuid
from typing import Any

from app.constants import RiskTier
from app.persona import user_address
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)

# --- Holographic Scene Graph ---
_holo_scenes: dict[str, dict] = {}
_holo_lock = __import__("threading").Lock()


def _default_scene() -> dict:
    """Create a default JARVIS holographic scene."""
    return {
        "id": str(uuid.uuid4())[:8],
        "created": time.time(),
        "layers": [],
        "camera": {"position": [0, 1.5, 3], "target": [0, 1, 0]},
        "lighting": {"ambient": 0.3, "directional": 0.7, "color": "#00ccff"},
        "theme": "jarvis_blue",
    }


class HolographicDisplaySkill(BaseSkill):
    name = "holographic_display"
    description = (
        "Universal holographic display system — render 3D visualizations, "
        "dashboards, schematics, and spatial data overlays. "
        "Supports WebGL, WebXR, and future spatial computing hardware."
    )
    examples = [
        "Show me a holographic dashboard",
        "Display the system status in 3D",
        "Project the building schematic",
        "Show security camera feeds holographically",
        "Render a 3D model of the network topology",
        "Create a holographic workspace",
        "Display device data as spatial overlay",
        "Show me a holographic globe with data points",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {
        "action": "create_scene|add_layer|remove_layer|list_scenes|clear|status|dashboard|schematic",
        "scene_id": "optional scene identifier",
        "layer_type": "panel|chart|model|stream|overlay|globe|blueprint|grid",
        "layer_data": "JSON object with layer-specific configuration",
        "dashboard_type": "system|security|comms|research|full",
        "title": "optional layer/scene title",
    }
    category = "perception"
    output_schema = {"required_keys": ["ok"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        action = (args.get("action") or "status").lower()

        if action == "create_scene":
            return self._create_scene(args)
        elif action == "add_layer":
            return self._add_layer(args)
        elif action == "remove_layer":
            return self._remove_layer(args)
        elif action == "list_scenes":
            return self._list_scenes()
        elif action == "clear":
            return self._clear_scenes()
        elif action == "status":
            return self._status()
        elif action == "dashboard":
            return self._create_dashboard(args)
        elif action == "schematic":
            return self._create_schematic(args)
        else:
            return {"error": f"Unknown action: {action}"}

    def _create_scene(self, args: dict) -> dict:
        scene = _default_scene()
        title = args.get("title") or "JARVIS Holographic Scene"
        scene["title"] = title

        with _holo_lock:
            _holo_scenes[scene["id"]] = scene

        self._broadcast_scene_update(scene)
        return {
            "ok": True,
            "scene_id": scene["id"],
            "title": title,
            "message": f"Holographic scene '{title}' created, {user_address()}.",
        }

    def _add_layer(self, args: dict) -> dict:
        scene_id = args.get("scene_id") or self._get_active_scene_id()
        layer_type = (args.get("layer_type") or "panel").lower()
        layer_data = args.get("layer_data") or {}
        title = args.get("title") or f"Layer {layer_type}"

        if isinstance(layer_data, str):
            try:
                layer_data = json.loads(layer_data)
            except json.JSONDecodeError:
                layer_data = {"content": layer_data}

        layer = {
            "id": str(uuid.uuid4())[:8],
            "type": layer_type,
            "title": title,
            "data": layer_data,
            "position": self._auto_position(scene_id),
            "visible": True,
            "opacity": 0.85,
            "created": time.time(),
        }

        with _holo_lock:
            scene = _holo_scenes.get(scene_id)
            if not scene:
                scene = _default_scene()
                scene["id"] = scene_id or scene["id"]
                _holo_scenes[scene["id"]] = scene
                scene_id = scene["id"]
            scene["layers"].append(layer)

        self._broadcast_scene_update(_holo_scenes.get(scene_id, {}))
        return {
            "ok": True,
            "scene_id": scene_id,
            "layer_id": layer["id"],
            "layer_type": layer_type,
            "message": f"Added {layer_type} layer '{title}' to holographic display.",
        }

    def _remove_layer(self, args: dict) -> dict:
        scene_id = args.get("scene_id") or self._get_active_scene_id()
        layer_id = args.get("layer_data") if isinstance(args.get("layer_data"), str) else ""

        with _holo_lock:
            scene = _holo_scenes.get(scene_id)
            if scene:
                scene["layers"] = [layer for layer in scene["layers"] if layer["id"] != layer_id]

        return {"ok": True, "removed": layer_id, "scene_id": scene_id}

    def _list_scenes(self) -> dict:
        with _holo_lock:
            scenes = []
            for sid, scene in _holo_scenes.items():
                scenes.append({
                    "scene_id": sid,
                    "title": scene.get("title", "Untitled"),
                    "layers": len(scene.get("layers", [])),
                    "created": scene.get("created"),
                })
        return {"ok": True, "scenes": scenes, "total": len(scenes)}

    def _clear_scenes(self) -> dict:
        with _holo_lock:
            count = len(_holo_scenes)
            _holo_scenes.clear()
        return {"ok": True, "cleared": count, "message": "All holographic scenes cleared."}

    def _status(self) -> dict:
        import os
        enabled = os.environ.get("JARVIS_HOLO_ENABLED", "false").lower() == "true"
        renderer = os.environ.get("JARVIS_HOLO_RENDERER", "webgl")
        port = int(os.environ.get("JARVIS_HOLO_PORT", "8780"))

        with _holo_lock:
            scene_count = len(_holo_scenes)
            total_layers = sum(len(s.get("layers", [])) for s in _holo_scenes.values())

        return {
            "ok": True,
            "enabled": enabled,
            "renderer": renderer,
            "port": port,
            "active_scenes": scene_count,
            "total_layers": total_layers,
            "supported_renderers": ["webgl", "webxr", "qt", "spatial"],
            "supported_layer_types": [
                "panel", "chart", "model", "stream", "overlay",
                "globe", "blueprint", "grid",
            ],
            "capabilities": {
                "3d_visualization": True,
                "real_time_streaming": True,
                "interactive_manipulation": True,
                "multi_display": True,
                "ar_overlay": renderer == "webxr",
                "spatial_computing": renderer == "spatial",
            },
        }

    def _create_dashboard(self, args: dict) -> dict:
        """Create a pre-configured holographic dashboard."""
        dash_type = (args.get("dashboard_type") or "full").lower()

        scene = _default_scene()
        scene["title"] = f"JARVIS {dash_type.title()} Dashboard"

        layers = []
        if dash_type in ("system", "full"):
            layers.append(self._system_panel())
        if dash_type in ("security", "full"):
            layers.append(self._security_panel())
        if dash_type in ("comms", "full"):
            layers.append(self._comms_panel())
        if dash_type in ("research", "full"):
            layers.append(self._research_panel())

        scene["layers"] = layers

        with _holo_lock:
            _holo_scenes[scene["id"]] = scene

        self._broadcast_scene_update(scene)
        return {
            "ok": True,
            "scene_id": scene["id"],
            "dashboard_type": dash_type,
            "layers": len(layers),
            "message": f"Holographic {dash_type} dashboard projected, {user_address()}.",
        }

    def _create_schematic(self, args: dict) -> dict:
        """Create a holographic schematic/blueprint display."""
        title = args.get("title") or "Schematic View"
        scene = _default_scene()
        scene["title"] = title
        scene["theme"] = "blueprint"
        scene["lighting"]["color"] = "#0066ff"
        scene["layers"].append({
            "id": str(uuid.uuid4())[:8],
            "type": "blueprint",
            "title": title,
            "data": {"grid": True, "wireframe": True, "annotations": True},
            "position": [0, 1.2, 0],
            "visible": True,
            "opacity": 0.9,
            "created": time.time(),
        })

        with _holo_lock:
            _holo_scenes[scene["id"]] = scene

        return {
            "ok": True,
            "scene_id": scene["id"],
            "title": title,
            "message": f"Holographic schematic '{title}' projected.",
        }

    # --- Panel generators ---

    def _system_panel(self) -> dict:
        data: dict[str, Any] = {}
        try:
            from app.world_state import get_world_state
            ws = get_world_state()
            data = {"cpu": ws.cpu_pct, "ram": ws.ram_pct, "disk": ws.disk_pct,
                    "battery": ws.battery_pct}
        except Exception:
            data = {"status": "collecting..."}
        return {
            "id": str(uuid.uuid4())[:8],
            "type": "chart",
            "title": "System Vitals",
            "data": data,
            "position": [-1.5, 1.5, 0],
            "visible": True,
            "opacity": 0.85,
            "created": time.time(),
        }

    def _security_panel(self) -> dict:
        data = {}
        try:
            from app.devices.safety_monitor import get_safety_state
            state = get_safety_state()
            data = {"level": state.level.value, "vision": state.vision_active,
                     "audio": state.audio_active, "devices": len(state.auto_armed_devices)}
        except Exception:
            data = {"level": "normal"}
        return {
            "id": str(uuid.uuid4())[:8],
            "type": "panel",
            "title": "Security Status",
            "data": data,
            "position": [1.5, 1.5, 0],
            "visible": True,
            "opacity": 0.85,
            "created": time.time(),
        }

    def _comms_panel(self) -> dict:
        return {
            "id": str(uuid.uuid4())[:8],
            "type": "stream",
            "title": "Communications",
            "data": {"inbox_count": 0, "drafts_pending": 0},
            "position": [-1.5, 0.5, 0],
            "visible": True,
            "opacity": 0.85,
            "created": time.time(),
        }

    def _research_panel(self) -> dict:
        return {
            "id": str(uuid.uuid4())[:8],
            "type": "panel",
            "title": "Research Workspace",
            "data": {"active_workspaces": 0, "indexed_papers": 0},
            "position": [1.5, 0.5, 0],
            "visible": True,
            "opacity": 0.85,
            "created": time.time(),
        }

    # --- Utility ---

    def _get_active_scene_id(self) -> str:
        with _holo_lock:
            if _holo_scenes:
                return next(iter(_holo_scenes))
        return "default"

    def _auto_position(self, scene_id: str) -> list[float]:
        with _holo_lock:
            scene = _holo_scenes.get(scene_id)
            n = len(scene["layers"]) if scene else 0
        # Arrange layers in a semicircle
        import math
        angle = (n * 0.6) - 1.0
        x = 1.8 * math.sin(angle)
        z = 1.8 * math.cos(angle) - 1.8
        return [round(x, 2), 1.2, round(z, 2)]

    def _broadcast_scene_update(self, scene: dict) -> None:
        """Broadcast scene update to connected holographic clients."""
        try:
            from app.event_bus import emit
            emit("holographic_update", {
                "scene_id": scene.get("id"),
                "layers": len(scene.get("layers", [])),
                "title": scene.get("title"),
            })
        except Exception:
            pass
