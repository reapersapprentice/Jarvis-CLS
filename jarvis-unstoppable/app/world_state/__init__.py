"""World-state engine: continuous live context model."""
from app.world_state.engine import get_world_state, update_field, world_state_snapshot

__all__ = ["get_world_state", "update_field", "world_state_snapshot"]
