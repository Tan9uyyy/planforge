from __future__ import annotations

from ..core.models import FixtureSpec, PlacedFixture, Room, WallSide
from .interior_solver import (
    generate_fixture_candidates,
    make_wall_placement,
    validate_placement_in_room,
)


def _make_placement(room: Room, spec: FixtureSpec, wall: WallSide, offset: float) -> PlacedFixture | None:
    return make_wall_placement(room, spec, wall, offset)


def _is_valid(room: Room, candidate: PlacedFixture, placed: list[PlacedFixture]) -> bool:
    return validate_placement_in_room(room, candidate, placed)


def generate_valid_layouts(
    room: Room,
    fixtures: list[FixtureSpec],
    step: float = 0.30,
    max_layouts: int = 500,
    use_mrv: bool = False,
) -> list[list[PlacedFixture]]:
    """Generate collision-free fixture combinations via backtracking with immediate pruning."""
    candidates_by_fixture: list[tuple[int, FixtureSpec, list[PlacedFixture]]] = [
        (idx, spec, generate_fixture_candidates(room, spec, step_m=step))
        for idx, spec in enumerate(fixtures)
    ]

    if use_mrv:
        candidates_by_fixture.sort(key=lambda item: (item[1].optional, len(item[2])))

    results: list[list[PlacedFixture]] = []

    def backtrack(pos: int, current: list[PlacedFixture]) -> None:
        if len(results) >= max_layouts:
            return
        if pos == len(candidates_by_fixture):
            results.append(list(current))
            return
        _, spec, opts = candidates_by_fixture[pos]
        for cand in opts:
            if len(results) >= max_layouts:
                return
            if validate_placement_in_room(room, cand, current):
                current.append(cand)
                backtrack(pos + 1, current)
                current.pop()
        if spec.optional and len(results) < max_layouts:
            backtrack(pos + 1, current)

    backtrack(0, [])
    return results
