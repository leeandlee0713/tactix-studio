"""Synthetic *broadcast-style* clip generator (main camera on the near touchline, panning with play).

Unlike ``generator.py`` (top-down ground truth only), this renders an actual video that looks like a
TV wide shot: perspective pitch with stripes and lines, a crowd band and ad boards above the far
touchline, a score bug, two kits plus a referee, and a camera that pans/tilts/zooms to follow the ball.
It is used to check that video analysis keeps players still when only the camera moves.

Coordinates follow SPEC: x = length 0..105 (left -> right on screen), y = width 0..68 with y=0 the far
touchline (top of the screen) and y=68 the near touchline (closest to the camera).

Usage::

    python -m tests.fixtures.synthetic.broadcast_video out.mp4 out_truth.json --seconds 40
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

PITCH_L = 105.0
PITCH_W = 68.0


@dataclass
class Camera:
    cam_x: float = 52.5
    dist: float = 38.0  # metres behind the near touchline
    height: float = 24.0
    f: float = 2300.0
    pan: float = 0.0  # radians, + looks to the right (towards x=105)
    tilt: float = 0.30  # radians below horizontal
    width: int = 1280
    height_px: int = 720

    def axes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        cp, sp = math.cos(self.pan), math.sin(self.pan)
        ct, st = math.cos(self.tilt), math.sin(self.tilt)
        forward = np.array([sp * ct, -cp * ct, -st])
        right = np.array([cp, sp, 0.0])
        down = np.cross(right, forward)
        return forward, right, down

    @property
    def centre(self) -> np.ndarray:
        return np.array([self.cam_x, PITCH_W + self.dist, self.height])

    def project(self, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """World (N,3) -> pixel (N,2) and depth (N,)."""
        fwd, right, down = self.axes()
        d = pts - self.centre
        z = d @ fwd
        u = self.width / 2 + self.f * (d @ right) / z
        v = self.height_px / 2 + self.f * (d @ down) / z
        return np.stack([u, v], axis=1), z


KIT_HOME = ((200, 40, 45), (245, 245, 245))  # shirt (RGB), shorts
KIT_AWAY = ((40, 80, 190), (25, 30, 60))
KIT_REF = ((235, 215, 40), (20, 20, 20))
KIT_GK_H = ((60, 180, 80), (40, 40, 40))
KIT_GK_A = ((240, 140, 30), (40, 40, 40))

# 4-3-3 shape for the left-to-right attacking home team, in "team units" (depth 0..1, width 0..1)
SHAPE_433 = [
    (0.00, 0.50),
    (0.22, 0.12), (0.18, 0.38), (0.18, 0.62), (0.22, 0.88),
    (0.45, 0.30), (0.40, 0.50), (0.45, 0.70),
    (0.70, 0.15), (0.75, 0.50), (0.70, 0.85),
]
SHAPE_442 = [
    (0.00, 0.50),
    (0.20, 0.12), (0.17, 0.38), (0.17, 0.62), (0.20, 0.88),
    (0.45, 0.12), (0.42, 0.38), (0.42, 0.62), (0.45, 0.88),
    (0.68, 0.40), (0.70, 0.60),
]


def ball_path(t: float) -> tuple[float, float]:
    """Ball wanders across the pitch so the camera has to pan both ways."""
    x = 52.5 + 30.0 * math.sin(t * 0.21) + 8.0 * math.sin(t * 0.77)
    y = 34.0 + 18.0 * math.sin(t * 0.33 + 1.0) + 4.0 * math.sin(t * 1.3)
    return float(np.clip(x, 3, 102)), float(np.clip(y, 3, 65))


def team_positions(t: float, home: bool) -> list[tuple[float, float]]:
    bx, by = ball_path(t)
    shape = SHAPE_433 if home else SHAPE_442
    out = []
    # team block follows the ball: depth span ~ 45 m, width span ~ 50 m
    block_len, block_w = 46.0, 52.0
    if home:
        back = np.clip(bx - 30.0, 6.0, 105 - block_len - 4)
    else:
        back = np.clip(105 - (bx + 30.0), 6.0, 105 - block_len - 4)
    shift_y = (by - 34.0) * 0.35
    for i, (d, w) in enumerate(shape):
        if i == 0:
            gx = 4.0 + (bx / 105.0) * 10.0 if home else 101.0 - ((105 - bx) / 105.0) * 10.0
            out.append((gx, 34.0 + shift_y * 0.3))
            continue
        x = back + d * block_len
        if not home:
            x = 105.0 - x
        y = 34.0 - block_w / 2 + w * block_w + shift_y
        # individual jitter so players are not rigid
        x += 1.2 * math.sin(t * (0.9 + 0.13 * i) + i)
        y += 1.0 * math.cos(t * (0.7 + 0.11 * i) + 2 * i)
        out.append((float(np.clip(x, 1, 104)), float(np.clip(y, 1, 67))))
    return out


def referee_position(t: float) -> tuple[float, float]:
    bx, by = ball_path(t)
    return float(np.clip(bx - 8, 2, 103)), float(np.clip(by + 10 if by < 40 else by - 10, 2, 66))


def _pitch_texture(px_per_m: int = 8) -> tuple[np.ndarray, int, int]:
    """Top-down pitch image (BGR) with mowing stripes and markings, including a 6 m apron."""
    apron = 30
    W = int((PITCH_L + 2 * apron) * px_per_m)
    H = int((PITCH_W + 2 * apron) * px_per_m)
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (58, 128, 52)
    # running track / concrete beyond a 5 m grass run-off
    run = 5
    img[:, : (apron - run) * px_per_m] = (70, 80, 80)
    img[:, (apron + int(PITCH_L) + run) * px_per_m :] = (70, 80, 80)
    img[: (apron - run) * px_per_m, :] = (70, 80, 80)
    img[(apron + int(PITCH_W) + run) * px_per_m :, :] = (70, 80, 80)
    stripe = 5.25
    for k in range(-1, 21):
        x0 = int((apron + k * stripe) * px_per_m)
        if k % 2 == 0:
            cv2.rectangle(img, (x0, 0), (x0 + int(stripe * px_per_m), H), (48, 112, 44), -1)
    noise = np.random.default_rng(3).normal(0, 4, img.shape).astype(np.int16)
    img = np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    def P(x: float, y: float) -> tuple[int, int]:
        return int((x + apron) * px_per_m), int((y + apron) * px_per_m)

    white = (235, 240, 240)
    th = max(1, int(0.12 * px_per_m))
    cv2.rectangle(img, P(0, 0), P(PITCH_L, PITCH_W), white, th)
    cv2.line(img, P(52.5, 0), P(52.5, PITCH_W), white, th)
    cv2.circle(img, P(52.5, 34), int(9.15 * px_per_m), white, th)
    for end in (0, 1):
        sx = 0 if end == 0 else PITCH_L
        sgn = 1 if end == 0 else -1
        cv2.rectangle(img, P(sx, 13.84), P(sx + sgn * 16.5, 54.16), white, th)
        cv2.rectangle(img, P(sx, 24.84), P(sx + sgn * 5.5, 43.16), white, th)
        cv2.circle(img, P(sx + sgn * 11, 34), 2, white, -1)
    return img, apron, px_per_m


def render(out_mp4: Path, out_json: Path, seconds: float = 40.0, fps: int = 25, dist: float = 38.0, cam_height: float = 24.0, zoom: float = 2300.0) -> None:
    tex, apron, ppm = _pitch_texture()
    cam = Camera(dist=dist, height=cam_height, f=zoom)
    W, Hh = cam.width, cam.height_px
    rng = np.random.default_rng(7)
    crowd = rng.integers(30, 200, size=(240, 800, 3), dtype=np.uint8)
    crowd = cv2.resize(crowd, (2400, 720), interpolation=cv2.INTER_NEAREST)

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{W}x{Hh}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-crf", "23", str(out_mp4),
        ],
        stdin=subprocess.PIPE,
    )
    truth: list[dict] = []
    pan_s, tilt_s, f_s = 0.0, 0.30, zoom
    n = int(seconds * fps)
    for fi in range(n):
        t = fi / fps
        bx, by = ball_path(t)
        # camera follows ball with lag, zooms out slightly when the ball is far away
        tgt_pan = math.atan2(bx - cam.cam_x, (PITCH_W + cam.dist) - by)
        dist_to_ball = math.hypot(bx - cam.cam_x, (PITCH_W + cam.dist) - by)
        tgt_tilt = math.atan2(cam.height, dist_to_ball) - 0.03
        tgt_f = zoom * (1.0 + 0.15 * math.sin(t * 0.17))
        k = 0.08
        pan_s += (tgt_pan - pan_s) * k
        tilt_s += (tgt_tilt - tilt_s) * k
        f_s += (tgt_f - f_s) * k
        cam.pan, cam.tilt, cam.f = pan_s, tilt_s, f_s

        # Ground homography: image -> texture px
        corners_img = np.array([[0, Hh * 0.2], [W, Hh * 0.2], [W, Hh], [0, Hh]], np.float64)
        fwd, right, down = cam.axes()
        C = cam.centre

        def ray_ground(u: float, v: float) -> np.ndarray:
            d = fwd * cam.f + right * (u - W / 2) + down * (v - Hh / 2)
            s = -C[2] / d[2]
            return C + s * d

        world = np.array([ray_ground(u, v)[:2] for u, v in corners_img])
        tex_pts = (world + apron) * ppm
        Hm = cv2.getPerspectiveTransform(tex_pts.astype(np.float32), corners_img.astype(np.float32))
        frame = cv2.warpPerspective(tex, Hm, (W, Hh), borderValue=(0, 0, 0))

        # Area beyond the far touchline apron: ad boards + crowd
        board_y = -5.0
        bl, _ = cam.project(np.array([[-20, board_y, 0.0], [125, board_y, 0.0]]))
        top_line = np.array([[-20.0, board_y, 1.0], [125.0, board_y, 1.0]])
        tl, _ = cam.project(top_line)
        us = np.arange(W)
        base_v = bl[0][1] + (us - bl[0][0]) * (bl[1][1] - bl[0][1]) / (bl[1][0] - bl[0][0])
        top_v = tl[0][1] + (us - tl[0][0]) * (tl[1][1] - tl[0][1]) / (tl[1][0] - tl[0][0])
        vv = np.arange(Hh)[:, None]
        stands = vv < base_v[None, :]
        boards = (vv >= top_v[None, :]) & stands
        off = int((pan_s * 900) % 1200)
        crowd_view = np.roll(crowd, -off, axis=1)[:Hh, :W]
        frame[stands] = crowd_view[stands]
        bcol = np.zeros((Hh, W, 3), np.uint8)
        seg = ((np.arange(W) + off * 2) // 160) % 3
        palette = np.array([[30, 30, 200], [200, 200, 200], [180, 60, 20]], np.uint8)
        bcol[:] = palette[seg][None, :, :]
        frame[boards] = bcol[boards]

        # Players as billboards sorted far -> near
        people = []
        for home in (True, False):
            for i, (x, y) in enumerate(team_positions(t, home)):
                if i == 0:
                    kit = KIT_GK_H if home else KIT_GK_A
                    role = "goalkeeper"
                else:
                    kit = KIT_HOME if home else KIT_AWAY
                    role = "player"
                people.append((x, y, kit, "home" if home else "away", i, role))
        rx, ry = referee_position(t)
        people.append((rx, ry, KIT_REF, "none", 99, "referee"))
        people.sort(key=lambda p: p[1])

        visible = []
        for x, y, kit, team, pid, role in people:
            pts, z = cam.project(np.array([[x, y, 0.0], [x, y, 1.82], [x + 0.25, y, 0.0]]))
            if z[0] <= 1:
                continue
            (fu, fv), (hu, hv) = pts[0], pts[1]
            half_w = max(1.0, abs(pts[2][0] - fu)) * 1.0
            hpx = fv - hv
            if fu < -20 or fu > W + 20 or fv < 0 or hv > Hh:
                continue
            shirt = tuple(int(c) for c in kit[0][::-1])
            shorts = tuple(int(c) for c in kit[1][::-1])
            skin = (120, 150, 190)
            # legs, shorts, shirt, head
            cv2.rectangle(frame, (int(fu - half_w * 0.8), int(fv - hpx * 0.42)), (int(fu + half_w * 0.8), int(fv)), (40, 40, 40), -1)
            cv2.rectangle(frame, (int(fu - half_w), int(fv - hpx * 0.55)), (int(fu + half_w), int(fv - hpx * 0.42)), shorts, -1)
            cv2.rectangle(frame, (int(fu - half_w * 1.1), int(fv - hpx * 0.86)), (int(fu + half_w * 1.1), int(fv - hpx * 0.55)), shirt, -1)
            cv2.circle(frame, (int(fu), int(fv - hpx * 0.93)), max(1, int(hpx * 0.07)), skin, -1)
            # shadow
            cv2.ellipse(frame, (int(fu + half_w), int(fv)), (int(half_w * 1.6), max(1, int(half_w * 0.4))), 0, 0, 360, (35, 80, 32), -1)
            if 0 <= fu < W and 0 <= fv < Hh:
                visible.append({"team": team, "id": pid, "role": role, "x": round(x, 3), "y": round(y, 3), "u": round(float(fu), 1), "v": round(float(fv), 1)})

        bp, bz = cam.project(np.array([[bx, by, 0.11]]))
        br = max(2, int(0.22 * cam.f / bz[0]))
        cv2.circle(frame, (int(bp[0][0]), int(bp[0][1])), br, (250, 250, 250), -1)

        # Score bug (TV overlay)
        cv2.rectangle(frame, (40, 30), (300, 70), (20, 20, 20), -1)
        cv2.rectangle(frame, (40, 30), (70, 70), (45, 40, 200), -1)
        cv2.rectangle(frame, (270, 30), (300, 70), (190, 80, 40), -1)
        cv2.putText(frame, f"HOM 1-0 AWY  {int(t // 60):02d}:{int(t % 60):02d}", (78, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (240, 240, 240), 1)

        proc.stdin.write(frame.tobytes())
        truth.append(
            {
                "t": round(t, 3),
                "camera": {"pan": pan_s, "tilt": tilt_s, "f": f_s},
                "ball": {"x": round(bx, 3), "y": round(by, 3)},
                "players": visible,
            }
        )
    proc.stdin.close()
    proc.wait()
    out_json.write_text(
        json.dumps(
            {
                "fps": fps,
                "width": W,
                "height": Hh,
                "camera_rig": {"cam_x": cam.cam_x, "dist": cam.dist, "height": cam.height},
                "frames": truth,
            }
        )
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_mp4", type=Path)
    ap.add_argument("out_json", type=Path)
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--dist", type=float, default=38.0)
    ap.add_argument("--cam-height", type=float, default=24.0)
    ap.add_argument("--zoom", type=float, default=2300.0)
    args = ap.parse_args()
    render(args.out_mp4, args.out_json, args.seconds, dist=args.dist, cam_height=args.cam_height, zoom=args.zoom)


if __name__ == "__main__":
    main()
