"""Burpee counter independent of the camera, UI, and pose estimation backend."""
from collections import deque
from dataclasses import dataclass
from math import acos, degrees, hypot
import numpy as np


STEPS = ("下蹲撑地", "后撤支撑", "收腿回蹲", "伸展跳起")
CUES = ("屈膝下蹲，双手靠近脚尖", "双腿向后伸直，身体保持平直",
        "双脚向前收回，回到蹲姿", "双手离地，伸直身体向上跳起")


@dataclass(frozen=True)
class Posture:
    squat: bool
    plank: bool
    upright: bool
    ankle: float
    torso: float


def posture(points, size):
    """points: MediaPipe x, y, visibility; size: (width, height)."""
    if points is None:
        return None
    limbs = points[[11, 12, 15, 16, 23, 24, 25, 26, 27, 28]].reshape(5, 2, 3)
    if not np.isfinite(limbs).all():
        return None
    weights = limbs[:, :, 2].clip(0, 1)
    if np.any(weights.max(axis=1) < (0.45, 0.25, 0.45, 0.30, 0.30)):
        return None
    # Favor the visible side rather than switching sides when the wrists cross.
    weights[weights < .20] = 0
    weights **= 2
    center = (limbs[:, :, :2] * weights[:, :, None]).sum(axis=1) / weights.sum(axis=1)[:, None]
    if center.min() < -.04 or center.max() > 1.04:
        return None
    shoulder, wrist, hip, knee, ankle = center * size
    torso = hypot(*(hip - shoulder))
    thigh, shin = hip - knee, ankle - knee
    legs = hypot(*thigh) * hypot(*shin)
    if torso < .055 * size[1] or legs < .025 * torso**2:
        return None
    bend = degrees(acos(max(-1, min(1, float(thigh @ shin) / legs))))
    vertical = (hip[1] - shoulder[1]) / torso
    hand = (wrist[1] - knee[1]) / torso
    squat = bend < 137 and hand > -.12 and (vertical < .90 or hand > .1)
    plank = abs(vertical) < .54 and bend > 147 and hand > -.10
    # Do not treat a raised knee as a jump when both ankles are visible.
    ankles_level = min(weights[4]) < .25 or abs(limbs[4, 0, 1] - limbs[4, 1, 1])*size[1] < .40*torso
    upright = vertical > .86 and bend > 145 and hand < -.55 and ankles_level
    return Posture(squat, plank, upright, float(ankle[1]), torso)


class BurpeeCounter:
    """Only consecutive, stable stages advance the counter. Times are in seconds."""
    def __init__(self):
        self.reps = []
        self.total_frames = 0
        self.tracked_frames = 0
        self.reset_motion()

    def reset_motion(self, visible_at=None):
        self.step = 0
        self.last_seen = visible_at
        self.last_match = None
        self.since = None
        self.since_upright = None
        self.plank_since = None
        self.floor = deque(maxlen=32)
        self.tracking = visible_at is not None
        self.missed = False

    def update(self, points, size, seconds):
        return self.observe(posture(points, size), seconds)

    def observe(self, pose, seconds):
        self.missed = False
        self.total_frames += 1
        if self.last_seen is not None and seconds - self.last_seen > .55:
            self.reset_motion()
        self.tracking = pose is not None
        if not pose:
            self.since = self.since_upright = self.plank_since = None
            return False
        self.tracked_frames += 1
        self.last_seen = seconds
        if self.step and seconds - self.last_match > 3.0:
            self.reset_motion(seconds)

        if pose.upright:
            if self.since_upright is None:
                self.since_upright = seconds
            if self.step and seconds - self.since_upright > (.6 if self.step == 3 else .12):
                self.reset_motion(seconds)
                self.missed = True
        else:
            self.since_upright = None

        if not pose.plank:
            self.plank_since = None
        elif self.plank_since is None:
            self.plank_since = seconds
        if self.step == 3 and pose.plank and seconds - self.plank_since > .22:
            # A spurious bent knee during support must not replace a real recovery.
            self.step = 2
            self.since = None
            self.floor.clear()
        if self.step == 3 and not pose.upright:
            self.floor.append(pose.ankle)
        jump = (pose.upright and bool(self.floor)
                and np.percentile(self.floor, 80) - pose.ankle > .16 * pose.torso)
        evidence = (pose.squat, pose.plank, pose.squat, jump)
        if self.step and evidence[self.step - 1]:
            self.last_match = seconds
        if not evidence[self.step]:
            self.since = None
            return False
        if self.since is None:
            self.since = seconds
            return False
        if seconds - self.since < .030:
            return False
        self.since = None
        self.step += 1
        self.last_match = seconds
        if self.step == 3:
            self.floor.append(pose.ankle)
        if self.step == 4:
            self.reps.append(round(seconds, 3))
            self.reset_motion(seconds)
            return True
        return False
