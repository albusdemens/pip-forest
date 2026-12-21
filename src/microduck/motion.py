"""Feedback control for one step of a validated plan. No language parsing here."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .commands import CommandError, Intent, yaw_from_quaternion
from .navigation import Navigator, signed_angle
from .vision import visual_target


def _turn_headings(pose):
    # The trunk can twist several degrees before either foot actually turns.
    # Measure changes at all three links so the ankle frames' fixed offsets cancel.
    bodies = pose.get("bodies", {})
    return [yaw_from_quaternion(pose["quaternion"])] + [
        yaw_from_quaternion(bodies[link]["quaternion"])
        for link in ("ankle_left", "ankle_right")
        if link in bodies
    ]


def describe_step(intent: Intent) -> str:
    if intent.action == "walk":
        return "Walking forward" if intent.vx > 0 else "Walking backward"
    if intent.action == "turn":
        return "Turning left" if intent.yaw > 0 else "Turning right"
    if intent.action == "goto":
        return f"Going to {intent.target}"
    if intent.action == "approach":
        return f"Approaching {intent.target}"
    if intent.action == "follow":
        return f"Following the {intent.target} path"
    return "Waiting" if intent.action == "wait" else "Stop"


@dataclass
class ActiveCommand:
    """All pending steps belong to this object. Dropping it cancels the entire plan."""

    steps: tuple[Intent, ...]
    index: int
    expires: float
    origin: tuple[float, float]
    heading: float
    route: list = field(default_factory=list)
    join_count: int = 0
    target_position: list | None = None
    target_frame: int = -1
    turned: float = 0.0
    previous_headings: list[float] = field(default_factory=list)
    status: str = ""

    @property
    def intent(self):
        return self.steps[self.index]

    @classmethod
    def start(cls, steps, index, now, pose, navigator: Navigator, vision):
        """Resolve targets against the actual pose and camera at the start of this step."""
        intent = steps[index]
        position = pose["position"][:2]
        heading = yaw_from_quaternion(pose["quaternion"])
        active = cls(steps, index, now + intent.duration, tuple(position), heading)
        active.status = describe_step(intent)
        if intent.action == "turn":
            active.previous_headings = _turn_headings(pose)
        elif intent.action == "goto":
            point = navigator.world.get("landmarks", {}).get(intent.target)
            if point is None:
                raise CommandError("Destination is missing from the map")
            active.route = navigator.path(position, point)
        elif intent.action == "follow":
            active.route, active.join_count = navigator.follow(
                position, heading, intent.target, intent.direction
            )
            if active.join_count:
                active.status = f"Joining the {intent.target} path"
        elif intent.action == "approach":
            scene = vision.state() if vision else {}
            target = visual_target(scene, intent.target, position)
            if target is None:
                raise CommandError(
                    f"No fresh camera view of a {intent.target}. Enable the camera and face it."
                )
            active.target_position = target["position"]
            active.target_frame = scene["frame_id"]
        return active

    def drive(self, pose, vision, now):
        """Return a velocity, None on success, or raise CommandError to abort all steps."""
        intent = self.intent
        position = pose["position"][:2]
        heading = yaw_from_quaternion(pose["quaternion"])
        if now >= self.expires:
            if self.join_count:
                raise CommandError("Time ran out before reaching the path. Try a longer walk.")
            if intent.action in {"goto", "approach"} or intent.angle_deg or intent.distance_m:
                raise CommandError("Time limit reached before the goal. Try a shorter move.")
            self.status = "Command complete — standing"
            return None
        if intent.action == "approach":
            return self._approach(position, heading, vision)
        if intent.action in {"goto", "follow"}:
            return self._navigate(position, heading)
        if intent.action == "turn":
            return self._turn(pose, now)
        if intent.action == "walk" and not intent.yaw:
            return self._straight(position, heading, now)
        return [intent.vx, intent.vy, intent.yaw]

    def _straight(self, position, heading, now):
        intent = self.intent
        dx, dy = position[0] - self.origin[0], position[1] - self.origin[1]
        sign = math.copysign(1, intent.vx)
        along = sign * (dx * math.cos(self.heading) + dy * math.sin(self.heading))
        cross = sign * (-dx * math.sin(self.heading) + dy * math.cos(self.heading))
        if intent.distance_m:
            left = intent.distance_m - along
            if left <= min(0.02, 0.1 * intent.distance_m):
                self.status = "Walk complete — standing"
                return None
            self.status = f"{describe_step(intent)} · {left:.2f} m remaining"
        # Below the gait's deadband, use short periods of real locomotion and
        # pause when ahead of the requested pace. Never modify the simulated pose.
        minimum = 0.10 if sign > 0 else 0.145
        speed = abs(intent.vx)
        elapsed = now + intent.duration - self.expires
        if speed < minimum and along > elapsed * speed + 0.01:
            return [0.0, 0.0, 0.0]
        # Heading alone cannot remove lateral drift from asymmetric footfalls.
        correction = 2.0 * signed_angle(self.heading - heading) - 4.0 * cross
        return [sign * max(speed, minimum), 0.0, max(-0.6, min(0.6, correction))]

    def _turn(self, pose, now):
        intent = self.intent
        # Unwrap yaw across ±π. Measure the turn from the pose at step start.
        headings = _turn_headings(pose)
        delta = sum(
            signed_angle(h - previous)
            for h, previous in zip(headings, self.previous_headings, strict=True)
        )
        self.turned += math.degrees(delta / len(headings))
        self.previous_headings = headings
        sign = math.copysign(1, intent.yaw)
        if intent.angle_deg:
            left = (intent.angle_deg - self.turned) * sign
            if left <= min(2.0, abs(intent.angle_deg) * 0.1):
                self.status = "Turn complete — standing"
                return None
            self.status = f"{describe_step(intent)} · {left:.0f}° remaining"
        minimum = 0.55 if sign > 0 else 0.5
        elapsed = now + intent.duration - self.expires
        if (
            abs(intent.yaw) < minimum
            and self.turned * sign > math.degrees(elapsed * abs(intent.yaw)) + 3
        ):
            return [0.0, 0.0, 0.0]
        return [0.0, 0.0, sign * max(abs(intent.yaw), minimum)]

    def _navigate(self, position, heading):
        while self.route and math.dist(position, self.route[0]) < 0.23:
            self.route.pop(0)
            if self.join_count:
                self.join_count -= 1
                if not self.join_count:
                    self.status = describe_step(self.intent)
        if not self.route:
            self.status = (
                f"Arrived at {self.intent.target}"
                if self.intent.action == "goto"
                else "Reached the end of the path"
            )
            return None
        dx, dy = self.route[0][0] - position[0], self.route[0][1] - position[1]
        angle = signed_angle(math.atan2(dy, dx) - heading)
        if abs(angle) > 1.0:
            # Align before walking if the first waypoint is beside or behind us.
            return [0.0, 0.0, 0.55 if angle > 0 else -0.5]
        return [0.15 * math.cos(angle), 0.0, max(-0.75, min(0.75, angle * 1.5))]

    def _approach(self, position, heading, vision):
        scene = vision.state() if vision else {}
        label = self.intent.target
        target = visual_target(scene, label, position, self.target_position)
        if target is None:
            raise CommandError(f"{label.capitalize()} is no longer visible")
        if scene["frame_id"] != self.target_frame:
            self.target_position = [
                0.6 * new + 0.4 * old
                for new, old in zip(target["position"], self.target_position, strict=True)
            ]
            self.target_frame = scene["frame_id"]
        distance = math.dist(position, self.target_position)
        if distance <= 0.65:
            self.status = f"Near the {label} — stopped at camera-estimated stand-off"
            return None
        dx, dy = self.target_position[0] - position[0], self.target_position[1] - position[1]
        angle = signed_angle(math.atan2(dy, dx) - heading)
        self.status = f"Approaching {label} · estimated {distance:.1f} m"
        if abs(angle) > 0.2:
            return [0.0, 0.0, math.copysign(0.5, angle)]
        return [0.15, 0.0, 0.0]
