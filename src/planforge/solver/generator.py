from __future__ import annotations
from ..core.geometry import Rect
from ..core.models import FixtureSpec, PlacedFixture, Room, WallSide


def _make_placement(room: Room, spec: FixtureSpec, wall: WallSide, offset: float) -> PlacedFixture | None:
    w, d, c = spec.width, spec.depth, spec.clearance
    if wall in ("north", "south"):
        if offset < 0 or offset + w > room.width + 1e-4:
            return None
        if wall == "north":
            body = Rect(offset, 0.0, offset + w, d)
            clear = Rect(offset, d, offset + w, d + c)
        else:
            body = Rect(offset, room.height - d, offset + w, room.height)
            clear = Rect(offset, room.height - d - c, offset + w, room.height - d)
    else:
        if offset < 0 or offset + w > room.height + 1e-4:
            return None
        if wall == "west":
            body = Rect(0.0, offset, d, offset + w)
            clear = Rect(d, offset, d + c, offset + w)
        else:
            body = Rect(room.width - d, offset, room.width, offset + w)
            clear = Rect(room.width - d - c, offset, room.width - d, offset + w)

    # Vérifier que la zone de manœuvre reste dans la pièce
    if clear.x1 < -1e-4 or clear.y1 < -1e-4 or clear.x2 > room.width + 1e-4 or clear.y2 > room.height + 1e-4:
        return None

    return PlacedFixture(spec=spec, wall=wall, offset=offset, body=body, clearance_zone=clear)


def _is_valid(room: Room, candidate: PlacedFixture, placed: list[PlacedFixture]) -> bool:
    # 1. Contraintes d'ouvrants (portes & fenêtres)
    for op in room.openings:
        door_box = op.clearance_rect(room.width, room.height)
        if door_box and candidate.body.overlaps(door_box):
            return False
        if op.kind == "window" and op.wall == candidate.wall:
            op_start, op_end = op.span()
            cand_start, cand_end = candidate.offset, candidate.offset + candidate.spec.width
            overlaps_window = not (cand_end <= op_start + 1e-4 or cand_start >= op_end - 1e-4)
            if overlaps_window and candidate.spec.height > op.sill_height:
                return False

    # 2. Collisions physiques et blocage des zones de dégagement
    for other in placed:
        if candidate.body.overlaps(other.body):
            return False
        if candidate.body.overlaps(other.clearance_zone):
            return False
        if candidate.clearance_zone.overlaps(other.body):
            return False

    return True


def generate_valid_layouts(
    room: Room,
    fixtures: list[FixtureSpec],
    step: float = 0.30,
    max_layouts: int = 500,
) -> list[list[PlacedFixture]]:
    """Génère les combinaisons valides par backtracking avec élagage immédiat."""
    walls: list[WallSide] = ["north", "south", "west", "east"]
    candidates_by_fixture: list[list[PlacedFixture]] = []

    for spec in fixtures:
        options: list[PlacedFixture] = []
        for wall in walls:
            max_len = room.width if wall in ("north", "south") else room.height
            pos = 0.0
            while pos + spec.width <= max_len + 1e-4:
                p = _make_placement(room, spec, wall, round(pos, 3))
                if p and _is_valid(room, p, []):
                    options.append(p)
                pos += step
        candidates_by_fixture.append(options)

    results: list[list[PlacedFixture]] = []

    def backtrack(idx: int, current: list[PlacedFixture]) -> None:
        if len(results) >= max_layouts:
            return
        if idx == len(fixtures):
            results.append(list(current))
            return
        for cand in candidates_by_fixture[idx]:
            if _is_valid(room, cand, current):
                current.append(cand)
                backtrack(idx + 1, current)
                current.pop()

    backtrack(0, [])
    return results