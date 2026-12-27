"""Training session and local report storage. No images are written to disk."""
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
import csv
import json
import math
import sqlite3
import threading
import time

# On Windows, MediaPipe 0.10.21 must load its native bindings before Qt.
import mediapipe as mp
import cv2
import numpy as np
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtGui import QImage

from algorithm import BurpeeCounter


ASSETS = Path(__file__).resolve().parent / "assets"
SOURCES = {"camera": "摄像头", "video": "本地视频", "sample": "示例视频"}
ENDINGS = {"goal": "目标达成", "stop": "手动结束", "eof": "视频结束", "error": "输入中断"}


def clock(seconds):
    mins, secs = divmod(int(seconds), 60)
    return f"{mins:02d}:{secs:02d}"


@dataclass(frozen=True)
class Plan:
    source: str = "camera"
    mode: str = "count"
    target: int = 10   # repetitions or seconds
    camera: int = 0
    path: str = ""
    fast: bool = False

    @property
    def input(self):
        if self.source == "camera":
            return self.camera
        if self.source == "sample":
            return str(ASSETS / "burpee_demo.mp4")
        return self.path

    @property
    def goal(self):
        if self.mode == "count":
            return f"定次 · {self.target}次"
        if self.mode == "time":
            return f"定时 · {self.target // 60}分钟"
        return "自由训练"

    def progress(self, count, seconds):
        if self.mode == "free":
            return 0
        return min(1, (count if self.mode == "count" else seconds) / self.target)


def pace(record):
    return round(60 * len(record["reps"]) / max(.01, record["elapsed"]), 1)


class History:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=2)
        self.db.execute("CREATE TABLE IF NOT EXISTS training(id INTEGER PRIMARY KEY, data TEXT NOT NULL)")

    def add(self, record):
        with self.db:
            return self.db.execute("INSERT INTO training(data) VALUES (?)",
                                   (json.dumps(record, ensure_ascii=False),)).lastrowid

    def rows(self):
        return [(i, json.loads(data)) for i, data in
                self.db.execute("SELECT id, data FROM training ORDER BY id DESC")]

    def remove(self, key):
        with self.db:
            self.db.execute("DELETE FROM training WHERE id=?", (key,))


def export_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(["开始时间", "来源", "模式", "结束原因", "完整次数", "时长(秒)", "次/分钟",
                      "可跟踪帧", "总帧数", "心率来源", "平均心率(bpm)", "最高心率(bpm)", "计数时刻(秒)"])
        for _, r in rows:
            p = Plan(**r["plan"])
            out.writerow([r["date"], SOURCES[p.source], p.goal, ENDINGS[r["end"]],
                          len(r["reps"]), r["elapsed"], pace(r), r["tracked"], r["frames"],
                          r["hr_kind"], r["hr_avg"] or "", r["hr_max"] or "",
                          "; ".join(map(str, r["reps"]))])


LINKS = ((11,12), (11,13), (13,15), (12,14), (14,16), (11,23), (12,24),
         (23,24), (23,25), (25,27), (24,26), (26,28), (27,31), (28,32))


def preview(frame, points=None):
    h, w = frame.shape[:2]
    if w > 1280:
        frame = cv2.resize(frame, (1280, round(1280*h/w)), interpolation=cv2.INTER_AREA)
        h, w = frame.shape[:2]
    if points is not None:
        xy = (points[:, :2] * (w, h)).astype(int)
        width = max(2, w // 400)
        for i, j in LINKS:
            if min(points[i, 2], points[j, 2]) > .35:
                cv2.line(frame, tuple(xy[i]), tuple(xy[j]), (88, 247, 191), width, cv2.LINE_AA)
                cv2.circle(frame, tuple(xy[i]), width+1, (59, 71, 24), -1, cv2.LINE_AA)
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    return QImage(rgb.data, w, h, rgb.strides[0], QImage.Format_RGB888).copy()


class VideoThread(QThread):
    ready = pyqtSignal(float)
    image = pyqtSignal(QImage)
    stats = pyqtSignal(dict)

    def __init__(self, plan, skeleton=True):
        super().__init__()
        self.plan = plan
        self.skeleton = skeleton
        self.started_at = None
        self.pause_at = None
        self.paused_time = 0
        self.cancel = threading.Event()
        self.epoch = 0
        self.counter = BurpeeCounter()
        self.elapsed = 0.
        self.error = ""
        self.outcome = None
        self.rep_frames = []

    def begin(self):
        self.date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.started_at = time.monotonic()

    def pause(self, paused):
        if paused:
            self.pause_at = time.monotonic()
        elif self.pause_at is not None:
            self.paused_time += time.monotonic() - self.pause_at
            self.epoch += 1
            self.pause_at = None

    def stop(self):
        self.cancel.set()

    def run(self):
        from contextlib import ExitStack
        reason = "stop"
        camera = self.plan.source == "camera"
        try:
            with ExitStack() as resources:
                if self.cancel.is_set():
                    return
                pose = resources.enter_context(mp.solutions.pose.Pose(model_complexity=0))
                cap = cv2.VideoCapture(self.plan.input)
                resources.callback(cap.release)
                if not cap.isOpened():
                    raise ValueError("无法打开摄像头，请检查权限、设备编号或占用情况。" if camera
                                     else "无法打开视频，请检查文件位置及编码格式。")
                reason = self.process(cap, pose, camera)
        except Exception as exc:
            self.error = str(exc)
            reason = "error"
        c = self.counter
        if c.total_frames:
            self.outcome = dict(plan=asdict(self.plan), date=self.date, end=reason,
                                elapsed=round(self.elapsed, 3), reps=c.reps, rep_frames=self.rep_frames,
                                frames=c.total_frames, tracked=c.tracked_frames, error=self.error,
                                hr_kind="", hr_avg=None, hr_max=None)

    def process(self, cap, pose, camera):
        fps = cap.get(cv2.CAP_PROP_FPS)
        n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        if not camera and (not math.isfinite(fps) or fps <= 0):
            raise ValueError("无法读取视频帧率，请重新导出为标准MP4。")
        total = int(n) if not camera and math.isfinite(n) and n > 0 else 0
        c = self.counter
        epoch = 0
        first = True
        last_image = 0
        while not self.cancel.is_set():
            if self.pause_at is not None:
                self.cancel.wait(.025)
                continue
            if camera and epoch != self.epoch:
                c.reset_motion()
                epoch = self.epoch
            ok, frame = cap.read()
            if not ok:
                if camera:
                    raise ValueError("摄像头画面中断，请确认连接后重试。")
                if first or c.total_frames + 1 < total:
                    raise ValueError("视频解码中断，请检查文件是否完整。")
                return "eof"
            if first:
                self.image.emit(preview(frame))
                self.ready.emit(total / fps if total else 0.)
                first = False
            if camera and self.started_at is None:
                self.image.emit(preview(frame))
                self.cancel.wait(.025)
                continue
            # Hold the very first file frame, even during a long preview.
            while self.started_at is None or self.pause_at is not None:
                if self.cancel.wait(.025):
                    return "stop"
            if self.cancel.is_set():
                break
            if camera:
                seconds = time.monotonic() - self.started_at - self.paused_time
                self.elapsed = seconds
            else:
                seconds = c.total_frames / fps
                self.elapsed = (c.total_frames + 1) / fps
            result = pose.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            points = None
            if result.pose_landmarks:
                points = np.array([(p.x, p.y, p.visibility) for p in result.pose_landmarks.landmark])
            counted = c.update(points, (frame.shape[1], frame.shape[0]), seconds)
            if counted:
                self.rep_frames.append(c.total_frames - 1)
            if counted or c.missed or time.monotonic() - last_image >= 1/30:
                self.image.emit(preview(frame, points if self.skeleton else None))
                self.stats.emit(dict(count=len(c.reps), elapsed=self.elapsed, tracked=c.tracking,
                                     step=c.step, counted=counted, missed=c.missed))
                last_image = time.monotonic()
            if self.plan.progress(len(c.reps), self.elapsed) == 1:
                return "goal"
            if not camera and not self.plan.fast:
                while not self.cancel.is_set():
                    left = self.started_at + self.paused_time + self.elapsed - time.monotonic()
                    if self.pause_at is None and left <= 0:
                        break
                    self.cancel.wait(.025 if self.pause_at else min(.025, left))
        return "stop"
