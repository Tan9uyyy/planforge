from __future__ import annotations

from .fixtures import FIXTURE_CATALOG, build_fixture_from_dict, get_fixture, list_fixtures_by_room_type, register_custom_fixture
from .profiles import PROFILE_CATALOG, WeightProfile, get_profile, normalize_weights
from .room_templates import ROOM_TEMPLATES, default_adjacencies_for_rooms, get_room_fixtures, infer_room_type

__all__ = [
    "FIXTURE_CATALOG",
    "PROFILE_CATALOG",
    "ROOM_TEMPLATES",
    "WeightProfile",
    "build_fixture_from_dict",
    "default_adjacencies_for_rooms",
    "get_fixture",
    "get_profile",
    "get_room_fixtures",
    "infer_room_type",
    "list_fixtures_by_room_type",
    "normalize_weights",
    "register_custom_fixture",
]
