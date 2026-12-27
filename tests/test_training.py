"""Run from the repository root with python -m unittest discover -s tests."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from algorithm import BurpeeCounter
from training import Plan, History, VideoThread, export_csv
from heart import parse_bpm


DATA = json.loads(Path(__file__).with_name("synthetic_landmarks.json").read_text("utf-8-sig"))
POSES = {key: np.array([[p["x"], p["y"], p["visibility"]] for p in value])
         for key, value in DATA["poses"].items()}
SIZE = (DATA["frame_width"], DATA["frame_height"])


def run_file(plan):
    job = VideoThread(plan)
    job.begin()
    job.start()
    job.wait()
    return job


def sequence(names, poses=POSES, frames=2, fps=30):
    counter = BurpeeCounter()
    for name in names:
        for _ in range(frames):
            counter.update(poses.get(name), SIZE, counter.total_frames/fps)
    return counter


class MotionTests(unittest.TestCase):
    def test_original_rules(self):
        for case in DATA["cases"]:
            with self.subTest(case=case["id"]):
                if case["expected_error"]:
                    with tempfile.TemporaryDirectory() as folder:
                        empty = Path(folder, "empty.mp4")
                        empty.touch()
                        job = run_file(Plan("video", path=str(empty)))
                        self.assertTrue(job.error)
                        self.assertIsNone(job.outcome)
                    continue
                c = BurpeeCounter()
                for part in case["sequence"]:
                    for _ in range(part["frames"]):
                        c.update(POSES.get(part["pose"]), SIZE, c.total_frames/DATA["fps"])
                self.assertEqual((len(c.reps), c.step),
                                 (case["expected_count"], case["expected_final_state"]))

    def test_scale_mirror_and_frame_rates(self):
        for scale, fps in ((.7, 15), (1., 30), (1.1, 60)):
            points = {k: p.copy() for k, p in POSES.items()}
            for p in points.values():
                p[:, :2] = .5 + (p[:, :2]-.5) * [-scale, scale]
            c = sequence(["squat", "plank", "squat", "jump"]*2, points, 5, fps)
            self.assertEqual(len(c.reps), 2)

    def test_lost_person_cannot_finish_previous_motion(self):
        c = sequence(["squat", "plank", "squat"] + [None]*12 + ["jump"])
        self.assertEqual((len(c.reps), c.step), (0, 0))

    def test_no_lift_or_only_one_foot(self):
        prefix = ["squat", "plank", "squat"]
        c = sequence(prefix + ["wait"]*13 + ["jump"])
        self.assertFalse(c.reps)
        jump = POSES["jump"].copy()
        jump[27, 1] = POSES["wait"][27, 1]
        self.assertFalse(sequence(prefix + ["jump"], dict(POSES, jump=jump)).reps)

    def test_low_confidence_does_not_advance(self):
        p = POSES["plank"].copy()
        p[15:17, 2] = .1
        c = sequence(["squat", "plank", "squat", "jump"], dict(POSES, plank=p))
        self.assertEqual(len(c.reps), 0)


class IntegrationTests(unittest.TestCase):
    def test_short_clip_and_report(self):
        job = run_file(Plan("sample", "free", 0, fast=True))
        self.assertFalse(job.error)
        r = job.outcome
        self.assertEqual((r["frames"], r["end"], len(r["reps"])), (98, "eof", 1))
        self.assertAlmostEqual(r["elapsed"], 6.86, places=2)
        self.assertTrue(79 <= r["rep_frames"][0] <= 90)
        with tempfile.TemporaryDirectory() as folder:
            db = History(Path(folder, "test.sqlite"))
            key = db.add(r)
            dest = Path(folder, "训练.csv")
            export_csv(dest, db.rows())
            with dest.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[1][4:6], ["1", "6.86"])
            self.assertEqual(rows[1][-1], str(r["reps"][0]))
            db.remove(key)
            self.assertEqual(db.rows(), [])
            db.db.close()

    def test_timed_goal_uses_media_seconds(self):
        job = run_file(Plan("sample", "time", 1, fast=True))
        self.assertFalse(job.error)
        self.assertEqual(job.outcome["end"], "goal")
        self.assertTrue(1 <= job.outcome["elapsed"] < 1.07)
        self.assertEqual(Plan(mode="time", target=300).goal, "定时 · 5分钟")

    def test_ble_packets(self):
        self.assertEqual(parse_bpm(bytes([0, 82])), 82)
        self.assertEqual(parse_bpm(bytes([7, 20, 1])), 276)
        for packet in (b"", bytes([1, 88]), bytes([4, 83]), bytes([0, 0])):
            self.assertIsNone(parse_bpm(packet))


if __name__ == "__main__":
    unittest.main()
