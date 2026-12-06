"""Block types shared by the bolt map scanner. Names never carry the 'minecraft:' prefix."""
from typing import Protocol

Pos = tuple[int, int, int]              # (x, y, z) world coordinates
Block = tuple[str, dict[str, str]]      # ("powered_rail", {"shape": "east_west", ...})

RAILS = frozenset({"rail", "powered_rail", "detector_rail", "activator_rail"})
PISTONS = frozenset({"piston", "sticky_piston", "piston_head"})
MODULE_CONTAINERS = frozenset({"chest", "hopper"})


class BlockSource(Protocol):
    def block_at(self, x: int, y: int, z: int) -> Block | None:
        """The block at a position; None for air or an unloaded / unreadable chunk."""
        ...
