"""Route planning on the same metre-scale map that Godot displays."""

import heapq
import itertools
import math

from .commands import CommandError


def signed_angle(radians: float) -> float:
    return math.atan2(math.sin(radians), math.cos(radians))


class Navigator:
    """Conservative grid planner using the same trunks as MuJoCo and Godot."""

    def __init__(self, world: dict, resolution: float = 0.5):
        self.world = world
        self.resolution = resolution
        self.limit = int((world.get("size_m", 100) / 2 - 0.5) / resolution)
        self.blocked = set()
        self.tree_cells = {}
        for tree in world.get("trees", []):
            x, y = tree["x"], tree["y"]
            # Map each trunk's contact area into every 1 m cell it touches.
            # This keeps the 50 Hz swept checks exact without scanning the entire forest.
            margin = tree["radius"] + 0.18
            for i in range(math.floor(x - margin), math.floor(x + margin) + 1):
                for j in range(math.floor(y - margin), math.floor(y + margin) + 1):
                    self.tree_cells.setdefault((i, j), []).append((x, y, margin))
            radius = tree["radius"] + 0.25 + resolution * 0.71
            for ix in range(
                math.floor((x - radius) / resolution), math.ceil((x + radius) / resolution) + 1
            ):
                for iy in range(
                    math.floor((y - radius) / resolution), math.ceil((y + radius) / resolution) + 1
                ):
                    if math.hypot(ix * resolution - x, iy * resolution - y) < radius:
                        self.blocked.add((ix, iy))

    def near_trunk(self, x, y):
        nearby = self.tree_cells.get((math.floor(x), math.floor(y)), ())
        return any(math.hypot(x - tx, y - ty) < radius for tx, ty, radius in nearby)

    def free(self, p):
        return max(abs(p[0]), abs(p[1])) <= self.limit and p not in self.blocked

    def path(self, start, end):
        r = self.resolution
        source = (round(start[0] / r), round(start[1] / r))
        goal = (round(end[0] / r), round(end[1] / r))
        if not self.free(source) or not self.free(goal):
            raise CommandError("Destination or current position is too close to an obstacle")
        frontier = [(0.0, source)]
        costs, previous = {source: 0.0}, {}
        while frontier:
            _, current = heapq.heappop(frontier)
            if current == goal:
                route = [goal]
                while route[-1] != source:
                    route.append(previous[route[-1]])
                points = [(p[0] * r, p[1] * r) for p in reversed(route[:-1])]
                points.append(tuple(end))
                return points
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                nxt = (current[0] + dx, current[1] + dy)
                if not self.free(nxt):
                    continue
                if (
                    dx
                    and dy
                    and (
                        not self.free((current[0] + dx, current[1]))
                        or not self.free((current[0], current[1] + dy))
                    )
                ):
                    continue
                cost = costs[current] + math.hypot(dx, dy)
                if cost < costs.get(nxt, math.inf):
                    costs[nxt] = cost
                    previous[nxt] = current
                    h = math.hypot(goal[0] - nxt[0], goal[1] - nxt[1])
                    heapq.heappush(frontier, (cost + h, nxt))
        raise CommandError("No clear route to that destination")

    @staticmethod
    def _project(position, points):
        """Project a pose onto the closest line segment. Works between map samples."""
        x, y = position[:2]
        best = None
        for i, ((ax, ay), (bx, by)) in enumerate(itertools.pairwise(points)):
            dx, dy = bx - ax, by - ay
            length_squared = dx * dx + dy * dy
            if not length_squared:
                continue
            t = min(1, max(0, ((x - ax) * dx + (y - ay) * dy) / length_squared))
            foot = ax + t * dx, ay + t * dy
            distance = math.hypot(x - foot[0], y - foot[1])
            if best is None or distance < best[0]:
                best = distance, foot, i, math.atan2(dy, dx)
        if best is None:
            raise CommandError("This path has no usable segments")
        return best

    def describe(self, position, heading):
        """Only navigable map features and robot pose. Wildlife stays camera-only."""
        x, y = position[:2]

        def relative(angle):
            return round(math.degrees(signed_angle(angle - heading)), 1)

        def point(p):
            dx, dy = p[0] - x, p[1] - y
            return {
                "distance_m": round(math.hypot(dx, dy), 2),
                "turn_deg": relative(math.atan2(dy, dx)),
            }

        paths = {}
        for name, points in self.world.get("paths", {}).items():
            distance, foot, _, tangent = self._project(position, points)
            paths[name] = {
                "distance_m": round(distance, 2),
                "forward_turn_deg": relative(tangent),
                "reverse_turn_deg": relative(tangent + math.pi),
                "forward_end_xy": points[-1],
                "reverse_end_xy": points[0],
            }
            if distance > 0.3:
                paths[name]["join_turn_deg"] = point(foot)["turn_deg"]
        return {
            "robot_xy_m": [round(x, 2), round(y, 2)],
            "heading_deg": round(math.degrees(heading), 1),
            "landmarks": {k: point(v) for k, v in self.world.get("landmarks", {}).items()},
            "paths": paths,
        }

    def follow(self, position, heading, name, direction):
        """Return waypoints and the number needed to join the path before following it."""
        points = self.world.get("paths", {}).get(name)
        if not points:
            raise CommandError("That path is missing from the map")
        distance, foot, i, tangent = self._project(position, points)
        forward = direction == "forward" if direction else math.cos(tangent - heading) >= 0
        # Join from the current pose. Once on the path, look ahead along the
        # centreline instead of taking grid shortcuts through a bend.
        route = self.path(position, foot) if distance > 0.45 else []
        join_count = len(route)
        ahead = points[i + 1 :] if forward else reversed(points[: i + 1])
        route.extend(tuple(p) for p in ahead if math.dist(foot, p) > 0.2)
        if not route:
            raise CommandError("At the end of this path. Try the opposite direction.")
        return route, join_count
