"""SDF World Parser and Wall-Aware A* Planner for House Fall-Response Navigation."""

from __future__ import annotations

import heapq
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class RectObstacle:
    cx: float
    cy: float
    sx: float
    sy: float
    is_wall: bool


@dataclass
class CircleObstacle:
    cx: float
    cy: float
    r: float


class SdfHousePlanner:
    """Loads walls & furniture directly from a Gazebo SDF (.world) file and plans
    doorway-routing A* paths with strict wall-occlusion checks."""

    def __init__(
        self,
        world_path: str,
        resolution: float = 0.10,
        hard_inflate: float = 0.28,
        soft_inflate: float = 0.55,
        wall_ray_pad: float = 0.04,
    ) -> None:
        self.world_path = world_path
        self.res = resolution
        self.hard_inflate = hard_inflate
        self.soft_inflate = soft_inflate
        self.wall_ray_pad = wall_ray_pad

        self.rects: List[RectObstacle] = []
        self.circles: List[CircleObstacle] = []
        self.min_x = -7.6
        self.min_y = -7.6
        self.grid_w = 152
        self.grid_h = 152

        self.blocked: List[bool] = []
        self.wall_raw: List[bool] = []
        self.soft_cost: List[float] = []
        self.free_cells: List[Tuple[int, int]] = []

        self._parse_sdf(world_path)
        self._build_grid()

    def _parse_sdf(self, world_path: str) -> None:
        tree = ET.parse(world_path)
        root = tree.getroot()
        world = root.find("world")
        if world is None:
            raise ValueError(f"No <world> tag found in {world_path}")

        for model in world.findall("model"):
            mname = model.attrib.get("name", "")
            if mname in ("ground_plane", "elderly_person", "elder") or mname.startswith("visitor"):
                continue
            is_wall = ("wall" in mname.lower()) or ("fence" in mname.lower())

            mx, my = 0.0, 0.0
            mpose = model.find("pose")
            if mpose is not None and mpose.text:
                parts = [float(v) for v in mpose.text.strip().split()]
                if len(parts) >= 2:
                    mx, my = parts[0], parts[1]

            for link in model.findall("link"):
                for col in link.findall("collision"):
                    cx, cy = mx, my
                    cpose = col.find("pose")
                    if cpose is not None and cpose.text:
                        parts = [float(v) for v in cpose.text.strip().split()]
                        if len(parts) >= 2:
                            cx += parts[0]
                            cy += parts[1]
                    geom = col.find("geometry")
                    if geom is None:
                        continue
                    box = geom.find("box")
                    cyl = geom.find("cylinder")
                    if box is not None:
                        sz = box.find("size")
                        if sz is not None and sz.text:
                            parts = [float(v) for v in sz.text.strip().split()]
                            if len(parts) >= 2:
                                self.rects.append(
                                    RectObstacle(cx, cy, parts[0], parts[1], is_wall)
                                )
                    elif cyl is not None:
                        rad = cyl.find("radius")
                        if rad is not None and rad.text:
                            self.circles.append(CircleObstacle(cx, cy, float(rad.text)))

        if not self.rects:
            raise ValueError(f"No obstacle boxes parsed from {world_path}")

    def _build_grid(self) -> None:
        minx = min(r.cx - r.sx * 0.5 for r in self.rects)
        maxx = max(r.cx + r.sx * 0.5 for r in self.rects)
        miny = min(r.cy - r.sy * 0.5 for r in self.rects)
        maxy = max(r.cy + r.sy * 0.5 for r in self.rects)

        self.min_x = math.floor((minx - 0.1) * 10.0) / 10.0
        self.min_y = math.floor((miny - 0.1) * 10.0) / 10.0
        self.grid_w = max(20, int(math.ceil((maxx + 0.1 - self.min_x) / self.res)))
        self.grid_h = max(20, int(math.ceil((maxy + 0.1 - self.min_y) / self.res)))

        total = self.grid_w * self.grid_h
        self.blocked = [False] * total
        self.wall_raw = [False] * total
        self.soft_cost = [0.0] * total
        self.free_cells = []

        for gy in range(self.grid_h):
            wy = self.min_y + (gy + 0.5) * self.res
            row_off = gy * self.grid_w
            for gx in range(self.grid_w):
                wx = self.min_x + (gx + 0.5) * self.res
                min_d = 10.0
                min_wall_d = 10.0
                for r in self.rects:
                    dx = max((r.cx - r.sx * 0.5) - wx, 0.0, wx - (r.cx + r.sx * 0.5))
                    dy = max((r.cy - r.sy * 0.5) - wy, 0.0, wy - (r.cy + r.sy * 0.5))
                    d = math.hypot(dx, dy)
                    if d < min_d:
                        min_d = d
                    if r.is_wall and d < min_wall_d:
                        min_wall_d = d
                for c in self.circles:
                    d = max(0.0, math.hypot(wx - c.cx, wy - c.cy) - c.r)
                    if d < min_d:
                        min_d = d

                idx = row_off + gx
                if min_wall_d <= self.wall_ray_pad:
                    self.wall_raw[idx] = True
                if min_d <= self.hard_inflate:
                    self.blocked[idx] = True
                else:
                    if min_d < self.soft_inflate:
                        self.soft_cost[idx] = (self.soft_inflate - min_d) * 14.0
                    if (
                        minx + 0.5 < wx < maxx - 0.5
                        and miny + 0.5 < wy < maxy - 0.5
                        and min_d > self.hard_inflate + 0.15
                    ):
                        self.free_cells.append((gx, gy))

    def in_bounds(self, gx: int, gy: int) -> bool:
        return 0 <= gx < self.grid_w and 0 <= gy < self.grid_h

    def to_idx(self, gx: int, gy: int) -> int:
        return gy * self.grid_w + gx

    def world_to_grid(self, wx: float, wy: float) -> Tuple[int, int]:
        gx = max(0, min(self.grid_w - 1, int(math.floor((wx - self.min_x) / self.res))))
        gy = max(0, min(self.grid_h - 1, int(math.floor((wy - self.min_y) / self.res))))
        return gx, gy

    def grid_to_world(self, gx: int, gy: int) -> Tuple[float, float]:
        return (self.min_x + (gx + 0.5) * self.res, self.min_y + (gy + 0.5) * self.res)

    def has_clear_wall_sight(self, x1: float, y1: float, x2: float, y2: float) -> bool:
        """Returns True iff no wall separates (x1, y1) and (x2, y2)."""
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(math.ceil(dist / (self.res * 0.4))))
        for i in range(steps + 1):
            t = i / steps
            gx, gy = self.world_to_grid(x1 + t * (x2 - x1), y1 + t * (y2 - y1))
            if self.wall_raw[self.to_idx(gx, gy)]:
                return False
        return True

    def line_of_sight(self, a: Tuple[float, float], b: Tuple[float, float]) -> bool:
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        steps = max(2, int(math.ceil(dist / (self.res * 0.5))))
        for i in range(steps + 1):
            t = i / steps
            gx, gy = self.world_to_grid(a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            if self.blocked[self.to_idx(gx, gy)]:
                return False
        return True

    def _find_nearest_free_same_side(
        self, sx: int, sy: int, ref_wx: float, ref_wy: float
    ) -> Tuple[int, int]:
        if not self.blocked[self.to_idx(sx, sy)]:
            return sx, sy
        from collections import deque

        vis = {self.to_idx(sx, sy)}
        q = deque([(sx, sy)])
        while q:
            x, y = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if not self.in_bounds(nx, ny):
                    continue
                ni = self.to_idx(nx, ny)
                if ni in vis:
                    continue
                vis.add(ni)
                if self.wall_raw[ni]:
                    continue  # Never cross walls!
                if not self.blocked[ni]:
                    wx, wy = self.grid_to_world(nx, ny)
                    if self.has_clear_wall_sight(wx, wy, ref_wx, ref_wy):
                        return nx, ny
                q.append((nx, ny))
        return sx, sy

    def find_person_approach_cell(
        self, px: float, py: float, robot_x: float, robot_y: float, stop_dist: float
    ) -> Tuple[int, int]:
        """Selects the best collision-free point right next to the fallen person
        on the SAME side of all walls (never behind a wall)."""
        pgx, pgy = self.world_to_grid(px, py)
        ideal_r = max(0.38, stop_dist - 0.08)
        best_cell: Optional[Tuple[int, int]] = None
        best_score = float("inf")
        search_r = 20

        for dy in range(-search_r, search_r + 1):
            for dx in range(-search_r, search_r + 1):
                gx, gy = pgx + dx, pgy + dy
                if not self.in_bounds(gx, gy):
                    continue
                idx = self.to_idx(gx, gy)
                if self.blocked[idx]:
                    continue
                wx, wy = self.grid_to_world(gx, gy)
                d_person = math.hypot(wx - px, wy - py)
                if d_person < 0.34 or d_person > 1.80:
                    continue
                if not self.has_clear_wall_sight(wx, wy, px, py):
                    continue
                score = (
                    abs(d_person - ideal_r) * 3.0
                    + self.soft_cost[idx] * 0.15
                    + math.hypot(wx - robot_x, wy - robot_y) * 0.05
                )
                if score < best_score:
                    best_score = score
                    best_cell = (gx, gy)

        if best_cell is not None:
            return best_cell
        return self._find_nearest_free_same_side(pgx, pgy, px, py)

    def plan_path(
        self,
        sx: float,
        sy: float,
        gx_w: float,
        gy_w: float,
        for_fall: bool = False,
        stop_dist: float = 0.90,
    ) -> List[Tuple[float, float]]:
        """Computes smoothed A* waypoints around walls and through doorways."""
        sgx0, sgy0 = self.world_to_grid(sx, sy)
        sgx, sgy = self._find_nearest_free_same_side(sgx0, sgy0, sx, sy)

        if for_fall:
            ggx, ggy = self.find_person_approach_cell(gx_w, gy_w, sx, sy, stop_dist)
        else:
            ggx0, ggy0 = self.world_to_grid(gx_w, gy_w)
            ggx, ggy = self._find_nearest_free_same_side(ggx0, ggy0, gx_w, gy_w)

        start = self.to_idx(sgx, sgy)
        goal = self.to_idx(ggx, ggy)

        g_score = {start: 0.0}
        parent = {}
        closed = set()
        pq: List[Tuple[float, int]] = [(math.hypot(ggx - sgx, ggy - sgy), start)]

        neighbors = (
            (1, 0, 1.0),
            (-1, 0, 1.0),
            (0, 1, 1.0),
            (0, -1, 1.0),
            (1, 1, 1.4142),
            (1, -1, 1.4142),
            (-1, 1, 1.4142),
            (-1, -1, 1.4142),
        )

        found = False
        while pq:
            _, cur = heapq.heappop(pq)
            if cur in closed:
                continue
            closed.add(cur)
            if cur == goal:
                found = True
                break
            cx = cur % self.grid_w
            cy = cur // self.grid_w
            cur_g = g_score[cur]
            for dx, dy, step_c in neighbors:
                nx, ny = cx + dx, cy + dy
                if not self.in_bounds(nx, ny):
                    continue
                ni = self.to_idx(nx, ny)
                if self.blocked[ni] or ni in closed:
                    continue
                if dx != 0 and dy != 0:
                    if self.blocked[self.to_idx(cx + dx, cy)] or self.blocked[self.to_idx(cx, cy + dy)]:
                        continue
                ng = cur_g + step_c + self.soft_cost[ni]
                if ng < g_score.get(ni, float("inf")):
                    g_score[ni] = ng
                    parent[ni] = cur
                    h = math.hypot(ggx - nx, ggy - ny)
                    heapq.heappush(pq, (ng + h, ni))

        if not found:
            return []

        raw: List[Tuple[float, float]] = []
        cur = goal
        while True:
            raw.append(self.grid_to_world(cur % self.grid_w, cur // self.grid_w))
            if cur == start:
                break
            cur = parent[cur]
        raw.reverse()

        # Line-of-sight smoothing
        waypoints: List[Tuple[float, float]] = [raw[0]]
        i = 0
        while i + 1 < len(raw):
            next_i = i + 1
            for j in range(len(raw) - 1, i + 1, -1):
                if self.line_of_sight(raw[i], raw[j]):
                    next_i = j
                    break
            waypoints.append(raw[next_i])
            i = next_i
        return waypoints
