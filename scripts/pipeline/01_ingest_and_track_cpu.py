#!/usr/bin/env python3
"""Stage 1 — ingest, shot filter and CPU tracking for ONE match (no GPU, no paid API).

    python scripts/pipeline/01_ingest_and_track_cpu.py --url "https://youtu.be/XXXX" --resume
    python scripts/pipeline/01_ingest_and_track_cpu.py --video match.mp4 --max-seconds 30

What it does
  1. yt-dlp downloads the match (<=720p MP4). If YouTube blocks the bot it retries with
     --cookies-from-browser chrome. Title/description are parsed for team names, score and date.
  2. Fast shot filter: HSV-histogram correlation finds cuts; green ratio, player scale and the main-camera
     line fit keep only MAIN_WIDE shots (close-ups, other angles, replays, half-time are dropped).
     Persistent broadcast graphics (scoreboard, logos) and lower-third banners are masked automatically.
  3. YOLOv8n is exported once to ONNX and run with ONNX Runtime on the CPU at --fps (default 3),
     ByteTrack links detections (with global camera-motion compensation between samples).
  4. Pitch lines -> main-camera fit -> keypoint RANSAC -> EMA homography: every player/ball gets 0..100
     pitch coordinates, every frame its visible-pitch polygon (fov_polygon).
  5. Identification data for later stages: shirt/shorts colour embedding per track, jersey-number OCR
     (rapidocr-onnxruntime, sharp frames only), best sharp crop per track; HOME/AWAY/GK/REF clustering.
  6. Every 5 minutes of video is a checkpoint (work/checkpoints/{match_id}_chunk_{idx}.json);
     --resume skips finished chunks after a crash, sleep or reboot.
Output: work/match_raw_{match_id}.json (+ work/crops/{match_id}/*.jpg)
"""
from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from tx_common import (PIPE_DIR, PITCH_L, PITCH_W, ROOT, dump_json, ffmpeg_exe, imwrite, load_json, log, r,  # noqa: E402
                       require, safe_id)

cv2 = require("cv2", "opencv-python-headless")
import tx_camera as camlib  # noqa: E402

PERSON, BALL = 0, 32


# ============================================================================ 1. ingest
def ingest(args, work: Path) -> tuple[Path, dict]:
    vids = work / "videos"
    vids.mkdir(parents=True, exist_ok=True)
    if args.video:
        src = Path(args.video).resolve()
        if not src.exists():
            sys.exit(f"영상 파일이 없어요: {src}")
        meta = {"source": str(src), "title": src.stem, "description": "", "upload_date": "", "video_id": ""}
        return src, meta
    yt_dlp = require("yt_dlp", "yt-dlp")
    ff = ffmpeg_exe()
    base_opts = {
        # H.264 first: AV1/VP9 sections would have to be re-encoded, which takes hours on a 2-core CPU
        "format": "bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=720][ext=mp4]+ba[ext=m4a]/"
                  "b[height<=720][ext=mp4]/bv*[height<=720]+ba/b[height<=720]/b",
        "merge_output_format": "mp4", "noplaylist": True, "quiet": True, "no_warnings": True,
        "outtmpl": str(vids / "%(id)s.%(ext)s"), "retries": 5, "fragment_retries": 5,
    }
    if ff:
        base_opts["ffmpeg_location"] = ff
    sec = section(args)
    if sec:
        from yt_dlp.utils import download_range_func

        base_opts["download_ranges"] = download_range_func([], [[sec[0], sec[1] + 2]])
        # no re-encode: the section starts on the nearest keyframe (a few seconds early at most)
        base_opts["force_keyframes_at_cuts"] = False
        base_opts["outtmpl"] = str(vids / f"%(id)s_{int(sec[0])}-{int(sec[1])}.%(ext)s")

    def attempt(extra):
        opts = dict(base_opts, **extra)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(args.url, download=True)
            path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
            return info, path

    tries = [{}]
    if args.cookies_browser:
        tries.append({"cookiesfrombrowser": (args.cookies_browser,)})
    last = None
    for i, extra in enumerate(tries):
        try:
            if i:
                log(f"  유튜브 봇 차단/로그인 요구 → --cookies-from-browser {args.cookies_browser} 로 다시 시도")
            info, path = attempt(extra)
            if not path.exists():
                cands = sorted(vids.glob(f"{info['id']}.*"), key=lambda p: p.stat().st_size, reverse=True)
                path = cands[0] if cands else path
            meta = {"source": args.url, "title": info.get("title") or "", "description": (info.get("description") or "")[:4000],
                    "upload_date": info.get("upload_date") or "", "video_id": info.get("id") or "",
                    "channel": info.get("channel") or info.get("uploader") or "", "duration": info.get("duration")}
            return path, meta
        except Exception as e:  # yt_dlp.utils.DownloadError and friends
            last = e
            msg = str(e).lower()
            if not any(k in msg for k in ("sign in", "bot", "429", "403", "cookies", "confirm", "login")):
                break
    raise RuntimeError(f"유튜브 다운로드 실패: {last}")


def parse_clock(v) -> float | None:
    """'1:02:30', '62:30', '3750' -> seconds."""
    if v in (None, ""):
        return None
    parts = [float(x) for x in str(v).split(":")]
    sec = 0.0
    for x in parts:
        sec = sec * 60 + x
    return sec


def section(args):
    """[start, end] in source-video seconds when only part of the video is analysed, else None."""
    a = parse_clock(args.start) or 0.0
    b = parse_clock(args.end)
    if args.max_seconds:
        b = a + float(args.max_seconds) if b is None else min(b, a + float(args.max_seconds))
    if a <= 0 and b is None:
        return None
    return [a, b if b is not None else 10 ** 6]


TEAM_SPLIT = re.compile(r"\s+(?:vs\.?|v\.?|VS\.?|V\.?|대|against)\s+|\s+[-–—]\s+", re.I)
SCORE_IN_TITLE = re.compile(r"^(.*?\D)\s*(\d{1,2})\s*[-–:]\s*(\d{1,2})\s*(\D.*)$")
NOISE = re.compile(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】|#\S+|\b(highlights?|full match|extended|live|하이라이트|풀경기|"
                   r"풀 ?매치|중계|생중계|다시보기|ㅣ|\|)\b", re.I)


def parse_meta(meta: dict) -> dict:
    """Team names / score / competition / date from the video title (and description as backup)."""
    title = meta.get("title", "")
    out = {"home": "", "away": "", "title_score": None, "competition": "", "date": ""}
    cleaned = re.split(r"\s*[|｜/ㅣ]\s*", NOISE.sub(" ", title))
    cands = sorted([c.strip() for c in cleaned if c.strip()], key=len, reverse=True)
    for c in cands + [title]:
        m = SCORE_IN_TITLE.match(c)
        if m and len(m.group(1).strip()) > 1 and len(m.group(4).strip()) > 1:
            out.update(home=m.group(1).strip(" -:"), away=m.group(4).strip(" -:"),
                       title_score=[int(m.group(2)), int(m.group(3))])
            break
        parts = TEAM_SPLIT.split(c, maxsplit=1)
        if len(parts) == 2 and all(1 < len(p.strip()) < 40 for p in parts):
            out.update(home=parts[0].strip(), away=parts[1].strip())
            break
    for k in ("home", "away"):
        out[k] = re.sub(r"\s+", " ", re.sub(r"\b(19|20)\d{2}(\s*[-/.]\s*\d{1,2}){0,2}\b", "", out[k])).strip(" -:,.")
    comp = re.search(r"(Premier League|La ?Liga|Serie A|Bundesliga|Ligue 1|Champions League|Europa League|K ?리그\s*\d?|"
                     r"K League\s*\d?|프리미어리그|챔피언스리그|월드컵|World Cup|아시안컵|FA ?Cup|J ?League)",
                     title + " " + meta.get("description", "")[:500], re.I)
    if comp:
        out["competition"] = comp.group(1)
    d = re.search(r"(20\d{2})[.\-/ ](\d{1,2})[.\-/ ](\d{1,2})", title + " " + meta.get("description", "")[:300])
    if d:
        out["date"] = f"{d.group(1)}-{int(d.group(2)):02d}-{int(d.group(3)):02d}"
    elif meta.get("upload_date"):
        u = meta["upload_date"]
        out["date"] = f"{u[:4]}-{u[4:6]}-{u[6:8]}"
    return out


# ============================================================================ 2. detector + tracker
class Detector:
    """YOLOv8n exported once to ONNX, run by ONNX Runtime on the CPU through Ultralytics' runtime."""

    def __init__(self, imgsz: int):
        ul = require("ultralytics")
        from ultralytics import YOLO

        models = PIPE_DIR / "models"
        models.mkdir(exist_ok=True)
        onnx = models / f"yolov8n_{imgsz}.onnx"
        if not onnx.exists():
            log(f"  최초 1회: yolov8n.pt → ONNX({imgsz}px) 변환 중...")
            cwd = os.getcwd()
            os.chdir(models)  # ultralytics downloads the .pt next to the working directory
            try:
                pt = YOLO("yolov8n.pt")
                exported = Path(pt.export(format="onnx", imgsz=imgsz, dynamic=False, simplify=True, device="cpu"))
                exported.replace(onnx)
            finally:
                os.chdir(cwd)
        self.model = YOLO(str(onnx), task="detect")
        self.imgsz = imgsz
        self.version = ul.__version__

    def __call__(self, bgr):
        res = self.model.predict(bgr, imgsz=self.imgsz, conf=0.08, classes=[PERSON, BALL], verbose=False, device="cpu")[0]
        b = res.boxes
        if b is None or len(b) == 0:
            return np.zeros((0, 6), np.float32)
        return np.concatenate([b.xyxy.cpu().numpy(), b.conf.cpu().numpy()[:, None], b.cls.cpu().numpy()[:, None]], 1)


class Tracker:
    """Ultralytics ByteTrack on person boxes in a camera-motion-compensated image frame."""

    def __init__(self, fps: float):
        import yaml
        import ultralytics
        from types import SimpleNamespace

        from ultralytics.trackers.byte_tracker import BYTETracker

        cfg = yaml.safe_load(open(Path(ultralytics.__file__).parent / "cfg/trackers/bytetrack.yaml", encoding="utf-8"))
        cfg.update(track_high_thresh=0.3, track_low_thresh=0.1, new_track_thresh=0.35,
                   track_buffer=max(4, int(round(fps * 2.5))), match_thresh=0.85, fuse_score=True)
        self._cls = BYTETracker
        self._args = SimpleNamespace(**cfg)
        self.reset()

    def reset(self):
        self.t = self._cls(self._args)

    def update(self, dets: np.ndarray, shape) -> np.ndarray:
        from ultralytics.engine.results import Boxes

        boxes = Boxes(dets.astype(np.float32), shape[:2])
        out = self.t.update(boxes, None)
        return np.asarray(out).reshape(-1, out.shape[1] if len(out) else 8)


# ============================================================================ 3. broadcast graphics
def overlay_setup(cap, n_frames: int, fps: float, window) -> dict:
    """Persistent graphics (scoreboard, channel logo) = edges that never move across sampled frames."""
    acc, n = None, 0
    a, b = window
    for t in np.linspace(a + min(5.0, (b - a) * 0.05), max(a + 1.0, b - 2), 60):
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000)
        ok, fr = cap.read()
        if not ok:
            continue
        small = cv2.resize(fr, (camlib.WORK_W, camlib.WORK_H), interpolation=cv2.INTER_AREA)
        e = cv2.Canny(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 80, 160) > 0
        acc = e.astype(np.float32) if acc is None else acc + e
        n += 1
    block = np.zeros((camlib.WORK_H, camlib.WORK_W), np.uint8)
    boxes, scoreboard = [], None
    if acc is not None and n >= 8:
        pers = (acc / n >= 0.55).astype(np.uint8)
        pers = cv2.dilate(pers, np.ones((9, 9), np.uint8))
        k, _, stats, _ = cv2.connectedComponentsWithStats(pers)
        for i in range(1, k):
            x, y, w, h, a = stats[i]
            if a < 120 or w > camlib.WORK_W * 0.9:
                continue
            boxes.append([int(x), int(y), int(w), int(h)])
            block[max(0, y - 3):y + h + 3, max(0, x - 3):x + w + 3] = 1
        # scoreboard = biggest persistent box in the top 32% or bottom 25% of the picture
        cand = [b for b in boxes if b[2] > 40 and (b[1] + b[3] < camlib.WORK_H * 0.32 or b[1] > camlib.WORK_H * 0.75)]
        if cand:
            scoreboard = max(cand, key=lambda b: b[2] * b[3])
    return {"block": block, "boxes": boxes, "scoreboard_work": scoreboard, "frames_sampled": n}


def banner_rows(small_bgr) -> np.ndarray:
    """Lower-third banners: wide bands in the bottom 35% with almost no grass."""
    hsv = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2HSV)
    g = cv2.inRange(hsv, (30, 40, 35), (95, 255, 255)) > 0
    h = small_bgr.shape[0]
    rows = np.zeros(h, bool)
    start = int(h * 0.65)
    frac = g[start:].mean(1)
    low = frac < 0.45
    run = 0
    for i, v in enumerate(low):
        run = run + 1 if v else 0
        if run >= 8:
            rows[start + i - run + 1:start + i + 1] = True
    return rows


# ============================================================================ 4. per-detection features
HUE_BINS = [(0, 8), (8, 20), (20, 30), (95, 105), (105, 125), (125, 150), (150, 170), (170, 181)]
EMB_DIM = 2 * (len(HUE_BINS) - 1 + 3) + 3


def _kit_hist(hsv_px) -> np.ndarray:
    """Hellinger-normalised colour histogram: 8 hue bins (chromatic pixels) + black / grey / white."""
    h, s, v = hsv_px[:, 0].astype(int), hsv_px[:, 1].astype(int), hsv_px[:, 2].astype(int)
    chrom = (s >= 60) & (v >= 50)
    out = [np.sum(chrom & (h >= a) & (h < b)) for a, b in HUE_BINS]
    out[0] += out.pop()  # red wraps around 180
    out += [np.sum(~chrom & (v < 70)), np.sum(~chrom & (v >= 70) & (v < 160)), np.sum(~chrom & (v >= 160))]
    hist = np.array(out, float)
    hist /= max(1.0, hist.sum())
    return np.sqrt(hist)


def color_embedding(bgr, box) -> np.ndarray | None:
    """[shirt hist(10), shorts hist(10), shirt Lab median(3)] - green grass pixels removed."""
    x1, y1, x2, y2 = [int(round(v)) for v in box[:4]]
    h, w = y2 - y1, x2 - x1
    if h < 16 or w < 5:
        return None
    crop = bgr[max(0, y1):y2, max(0, x1):x2]
    if crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    notgreen = ~((hsv[..., 0] >= 30) & (hsv[..., 0] <= 95) & (hsv[..., 1] > 40))
    parts, lab_med = [], None
    for r0, r1 in ((0.15, 0.48), (0.50, 0.70)):
        a, b = int(h * r0), max(int(h * r0) + 1, int(h * r1))
        c0, c1 = int(w * 0.25), max(int(w * 0.25) + 1, int(w * 0.75))
        m = notgreen[a:b, c0:c1]
        px = hsv[a:b, c0:c1][m]
        if len(px) < 6:
            return None
        parts.append(_kit_hist(px))
        if lab_med is None:
            lab_med = np.median(lab[a:b, c0:c1][m].astype(float), 0)
    return np.concatenate(parts + [lab_med])


def sharpness(gray) -> float:
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


class JerseyOCR:
    def __init__(self):
        try:
            from rapidocr_onnxruntime import RapidOCR

            self.engine = RapidOCR()
        except Exception as e:  # keep going without numbers
            log(f"  (등번호 OCR 비활성: {e})")
            self.engine = None

    def read(self, img) -> list[tuple[str, float]]:
        if self.engine is None:
            return []
        try:
            res, _ = self.engine(img)
        except Exception:
            return []
        return [(str(t), float(s)) for _, t, s in (res or [])]


def parse_number(reads) -> tuple[int, float] | None:
    best = None
    for text, s in reads:
        d = re.sub(r"[^0-9]", "", text.replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1"))
        if 1 <= len(d) <= 2 and 1 <= int(d) <= 99 and s >= 0.5:
            if best is None or s > best[1]:
                best = (int(d), s)
    return best


# ============================================================================ 5. chunk processing
class MatchState:
    def __init__(self, args, work, match_id, video, setup, det):
        self.args, self.work, self.match_id, self.video, self.setup = args, work, match_id, video, setup
        self.det = det
        self.ocr = JerseyOCR()
        self.fitter = camlib.CameraFitter(tuple(setup["camera"]))
        self.block = np.array(setup["block"], np.uint8)


def process_chunk(ms: MatchState, idx: int, t0: float, t1: float, fps_v: float) -> dict:
    args = ms.args
    cap = cv2.VideoCapture(str(ms.video))
    cap.set(cv2.CAP_PROP_POS_MSEC, t0 * 1000)
    trackers = [Tracker(args.fps) for _ in range(3)]  # one ByteTrack per kit: no cross-team ID switches
    kit = ms.setup.get("kit_model")
    step = 1.0 / args.fps
    next_t = t0
    frames, shots, sb_reads = [], [], []
    tracks: dict[int, dict] = {}
    best_crops: dict[int, tuple[float, np.ndarray]] = {}
    prev_hist, prev_gray, prev_params, H_prev = None, None, None, None
    shot_idx, shot_frames, skip_shot = 0, [], False
    offset = np.zeros(2)
    single_no = [0]
    last_sb = -1e9
    ocr_calls = 0
    sb = ms.setup.get("scoreboard_px")
    stats = defaultdict(int)
    frame_no = int(round(cap.get(cv2.CAP_PROP_POS_FRAMES)))
    t_start = time.time()

    def close_shot():
        nonlocal shot_frames
        if not shot_frames:
            return
        types = [f["ty"] for f in shot_frames]
        n_wide = types.count("MAIN_WIDE")
        label = "MAIN_WIDE" if n_wide >= max(1, 0.5 * len(types)) else max(set(types), key=types.count)
        shots.append({"id": idx * 10000 + shot_idx, "t0": shot_frames[0]["t"], "t1": shot_frames[-1]["t"] + step,
                      "type": label, "n": len(types), "green": r(np.mean([f.get("g", 0) for f in shot_frames]), 2)})
        if label != "MAIN_WIDE":
            for f in shot_frames:  # isolated "wide" frames inside close-up shots are not trusted
                if f["ty"] == "MAIN_WIDE":
                    f["ty"] = "WIDE_IN_OTHER_SHOT"
        frames.extend(shot_frames)
        shot_frames = []

    while True:
        ok = cap.grab()
        if not ok:
            break
        t = frame_no / fps_v
        frame_no += 1
        if t >= t1:
            break
        if t + 1e-6 < next_t:
            continue
        next_t += step
        ok, fr = cap.retrieve()
        if not ok:
            continue
        H, W = fr.shape[:2]
        small = cv2.resize(fr, (camlib.WORK_W, camlib.WORK_H), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [30, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        cut = prev_hist is not None and cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL) < 0.55
        if cut:
            close_shot()
            shot_idx += 1
            for tk in trackers:
                tk.reset()
            prev_params, H_prev, skip_shot = None, None, False
            offset[:] = 0
            stats["cuts"] += 1
        elif prev_gray is not None:
            (dx, dy), _ = cv2.phaseCorrelate(np.float32(prev_gray), np.float32(gray))
            offset += np.array([dx * W / camlib.WORK_W, dy * H / camlib.WORK_H])
        prev_hist, prev_gray = hist, gray
        sid = idx * 10000 + shot_idx

        # ---- scoreboard OCR (every 5 s, any shot type)
        if sb and t - last_sb >= args.scoreboard_every:
            last_sb = t
            x, y, w, h = sb
            roi = fr[max(0, y):y + h, max(0, x):x + w]
            if roi.size:
                roi = cv2.resize(roi, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
                toks = ms.ocr.read(roi)
                if toks:
                    sb_reads.append([r(t, 1), [[tx, r(s, 2)] for tx, s in toks]])

        block = ms.block.copy()
        brow = banner_rows(small)
        block[brow, :] = 1
        green = cv2.inRange(hsv, (30, 40, 35), (95, 255, 255)) > 0
        g_ratio = float(green[block == 0].mean()) if (block == 0).any() else 0.0
        rec = {"t": r(t, 2), "s": sid, "ty": "OTHER", "g": r(g_ratio, 2)}
        if skip_shot or g_ratio < args.min_green:
            stats["skipped_fast"] += 1
            shot_frames.append(rec)
            if len(shot_frames) >= 3 and all(f["ty"] == "OTHER" and f["g"] < 0.2 for f in shot_frames[-3:]):
                skip_shot = True  # clearly not a pitch view: skip detection until the next cut
            continue

        dets = ms.det(fr)
        stats["detected"] += 1
        persons = dets[dets[:, 5] == PERSON]
        balls = dets[dets[:, 5] == BALL]
        # drop detections inside graphics / banners
        if len(persons):
            cx = ((persons[:, 0] + persons[:, 2]) / 2 * camlib.WORK_W / W).astype(int).clip(0, camlib.WORK_W - 1)
            cy = (persons[:, 3] * camlib.WORK_H / H).astype(int).clip(0, camlib.WORK_H - 1)
            persons = persons[block[cy, cx] == 0]
        strong = persons[persons[:, 4] >= 0.3] if len(persons) else persons
        if len(strong) >= 3 and np.median(strong[:, 3] - strong[:, 1]) > 0.17 * H:
            rec["ty"] = "CLOSEUP"
            shot_frames.append(rec)
            continue
        if len(strong) < 4:
            shot_frames.append(rec)
            continue

        feat = camlib.line_features(fr, block, persons[:, :4][persons[:, 4] >= 0.2])
        params, score = ms.fitter.fit(feat, prev_params)
        rec["cs"] = r(score, 3)
        if params is None or score >= ms.fitter.GOOD:
            rec["ty"] = "OTHER_CAM"  # keep prev_params: the next frame of this shot warm-starts from the last good view
            shot_frames.append(rec)
            continue
        H_cam = camlib.H_from_params(params, ms.fitter.cam)
        H_use, src = H_cam, "camera"
        for name, fn in (("ransac_kp", camlib.ransac_refine), ("ransac_lines", camlib.icp_refine)):
            H_r = fn(H_use, feat)
            H_r = H_r[0] if isinstance(H_r, tuple) else H_r
            if H_r is not None and camlib.plausible(H_r):
                s_r, _ = camlib.score_H(H_r, feat)
                if s_r < score - 0.005:
                    H_use, src, score = H_r, name, s_r
        H_s = camlib.ema_H(H_prev, H_use, alpha=0.6)
        H_prev, prev_params = H_s, params
        rec.update(ty="MAIN_WIDE", cam=[r(v, 2) for v in params], hsrc=src, cs=r(score, 3))
        Hinv = np.linalg.inv(H_s)  # work image -> world metres
        rec["H"] = [r(v, 7) for v in (np.diag([1, 1, 1.0]) @ Hinv @ np.diag(
            [camlib.WORK_W / W, camlib.WORK_H / H, 1.0])).ravel()]  # full-res image -> world metres
        rec["fov"] = camlib.fov_polygon(H_s)

        def to_pitch(px, py):
            p, w = camlib.apply_H(Hinv, [(px * camlib.WORK_W / W, py * camlib.WORK_H / H)])
            if w[0] <= 0:
                return None
            x, y = p[0]
            if -3 <= x <= PITCH_L + 3 and -3 <= y <= PITCH_W + 3:
                return (x / PITCH_L * 100.0, y / PITCH_W * 100.0)
            return None

        # ---- tracking (camera-motion compensated, boxes enlarged so 3 fps motion still overlaps)
        comp = persons.copy()
        if len(comp):
            comp[:, [0, 2]] -= offset[0]
            comp[:, [1, 3]] -= offset[1]
            cxs, cys = (comp[:, 0] + comp[:, 2]) / 2, (comp[:, 1] + comp[:, 3]) / 2
            ws, hs = (comp[:, 2] - comp[:, 0]) * 1.5, (comp[:, 3] - comp[:, 1]) * 0.8
            comp[:, 0], comp[:, 2], comp[:, 1], comp[:, 3] = cxs - ws, cxs + ws, cys - hs, cys + hs
        embs_det = [color_embedding(fr, b) for b in persons]
        kits = np.array([kit_of(kit, e) for e in embs_det], int)
        matched = {}
        for k in range(3):
            idx_k = np.nonzero(kits == k)[0]
            if not len(idx_k):
                continue
            trk = trackers[k].update(comp[idx_k], fr.shape)
            for row in trk:
                di = int(row[7])
                if 0 <= di < len(idx_k):
                    matched[int(idx_k[di])] = int(row[4]) + k * 20000
        plist = []
        for di in range(len(persons)):
            box = persons[di]
            if di not in matched and box[4] < 0.3:
                continue
            if di in matched:
                tid = sid * 100000 + matched[di]
            else:  # unconfirmed detection: still an observed player, kept as a one-sample track
                single_no[0] += 1
                tid = sid * 100000 + 50000 + single_no[0]
            pos = to_pitch((box[0] + box[2]) / 2, box[3])
            if pos is None:
                continue
            tr = tracks.setdefault(tid, {"n": 0, "emb": np.zeros(EMB_DIM), "ne": 0, "jv": {}, "ocr_n": 0, "ocr_t": -1e9,
                                         "t0": rec["t"], "sx": 0.0, "sy": 0.0, "hmax": 0.0})
            tr["n"] += 1
            tr["t1"] = rec["t"]
            tr["sx"] += pos[0]
            tr["sy"] += pos[1]
            e = embs_det[di]
            tr.setdefault("kc", [0, 0, 0])[int(kits[di])] += 1
            if e is not None:
                tr["emb"] += e
                tr["ne"] += 1
            bh = box[3] - box[1]
            tr["hmax"] = max(tr["hmax"], float(bh))
            plist.append([tid, r(pos[0], 2), r(pos[1], 2), int(box[0]), int(box[1]), int(box[2]), int(box[3]), r(box[4], 2),
                          int(kits[di])])
            # jersey OCR + best crop on sharp, large-enough players
            if bh >= args.ocr_min_h * H:
                x1, y1, x2, y2 = [int(v) for v in box[:4]]
                crop = fr[max(0, y1):y2, max(0, x1):x2]
                if crop.size == 0:
                    continue
                gc = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                sh = sharpness(gc)
                q = bh * min(sh, 400.0)
                if tid not in best_crops or q > best_crops[tid][0]:
                    pad = int(0.15 * bh)
                    big = fr[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad].copy()
                    best_crops[tid] = (q, big)
                if (di in matched and sh >= args.ocr_min_sharp and tr["ocr_n"] < 3 and rec["t"] - tr["ocr_t"] >= 1.5
                        and ocr_calls < args.ocr_budget):
                    tr["ocr_n"] += 1
                    tr["ocr_t"] = rec["t"]
                    ocr_calls += 1
                    torso = crop[int(0.10 * bh):int(0.62 * bh)]
                    if torso.size:
                        torso = cv2.resize(torso, None, fx=128 / max(1, torso.shape[0]), fy=128 / max(1, torso.shape[0]),
                                           interpolation=cv2.INTER_CUBIC)
                        num = parse_number(ms.ocr.read(torso))
                        if num:
                            tr["jv"][str(num[0])] = r(tr["jv"].get(str(num[0]), 0) + num[1], 3)
        rec["p"] = plist
        # ---- ball: best small detection on the pitch
        if len(balls):
            bs = balls[((balls[:, 2] - balls[:, 0]) < 0.03 * W)]
            bs = bs[bs[:, 4] >= 0.12] if len(bs) else bs
            if len(bs):
                b = bs[np.argmax(bs[:, 4])]
                pos = to_pitch((b[0] + b[2]) / 2, (b[1] + b[3]) / 2 + 0.5 * (b[3] - b[1]))
                if pos:
                    rec["b"] = [r(pos[0], 2), r(pos[1], 2), int((b[0] + b[2]) / 2), int((b[1] + b[3]) / 2), r(b[4], 2)]
        stats["main_wide"] += 1
        shot_frames.append(rec)
    close_shot()
    cap.release()

    crop_dir = ms.work / "crops" / ms.match_id
    crop_dir.mkdir(parents=True, exist_ok=True)
    for tid, (_, img) in best_crops.items():
        if tracks.get(tid, {}).get("n", 0) >= 3:
            imwrite(crop_dir / f"{tid}.jpg", img, 88)
            tracks[tid]["crop"] = f"crops/{ms.match_id}/{tid}.jpg"
    for tr in tracks.values():
        tr["emb"] = [r(v, 3) for v in (tr["emb"] / tr["ne"]).tolist()] if tr["ne"] else None
        tr["mx"], tr["my"] = r(tr.pop("sx") / tr["n"], 2), r(tr.pop("sy") / tr["n"], 2)
        tr.pop("ocr_t", None)
    stats["ocr_calls"] = ocr_calls
    stats["seconds"] = r(time.time() - t_start, 1)
    return {"schema": "tactix.chunk/1", "match_id": ms.match_id, "chunk": idx, "t0": t0, "t1": t1, "complete": True,
            "frames": frames, "shots": shots, "tracks": {str(k): v for k, v in tracks.items()},
            "scoreboard": sb_reads, "stats": dict(stats)}


# ============================================================================ 6. setup (once per match)
def calibrate_camera(video: Path, det: Detector, block: np.ndarray, window) -> dict:
    """Pick the main-camera position (distance behind the near touchline, height) that best explains wide frames."""
    cap = cv2.VideoCapture(str(video))
    feats, embs = [], []
    a, b = window
    for t in np.linspace(a + min(3.0, (b - a) * 0.1), max(a + 1.0, b - 1), 40):
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000)
        ok, fr = cap.read()
        if not ok:
            continue
        small = cv2.resize(fr, (camlib.WORK_W, camlib.WORK_H))
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        g = (cv2.inRange(hsv, (30, 40, 35), (95, 255, 255)) > 0)[block == 0].mean()
        if g < 0.45:
            continue
        d = det(fr)
        p = d[(d[:, 5] == PERSON) & (d[:, 4] >= 0.3)]
        if len(p) < 6 or np.median(p[:, 3] - p[:, 1]) > 0.12 * fr.shape[0]:
            continue
        for b in p:
            e = color_embedding(fr, b)
            if e is not None:
                embs.append(e)
        b2 = block.copy()
        b2[banner_rows(small), :] = 1  # lower-third graphics would look like pitch lines
        f = camlib.line_features(fr, b2, p[:, :4])
        if f["n_line_px"] > 300:
            feats.append(f)
    cap.release()
    kit = fit_kit_model(embs)
    cands = [(d, h) for d in (15, 25, 40, 60) for h in (10, 15, 22)]
    if not feats:
        return {"camera": [52.5, PITCH_W + 38.0, 20.0], "calib_frames": 0, "calib_score": None, "kit_model": kit}
    # cascade: every frame keeps its best view so far and warm-starts the next camera position from it,
    # so one unlucky cold start cannot decide the camera
    feats = [feats[i] for i in np.unique(np.linspace(0, len(feats) - 1, min(8, len(feats))).astype(int))]
    views = [None] * len(feats)
    table = []
    for d, h in cands:
        fitter = camlib.CameraFitter((52.5, PITCH_W + d, h))
        scores = []
        for i, f in enumerate(feats):
            p, sc = fitter.fit(f, views[i]) if views[i] is not None else fitter.fit(f)
            if views[i] is not None and sc >= 0.3:
                p2, sc2 = fitter.fit(f)
                if sc2 < sc:
                    p, sc = p2, sc2
            if p is not None and (views[i] is None or sc < 0.3):
                views[i] = p
            scores.append(sc)
        table.append((float(np.median(scores)), (52.5, PITCH_W + d, h)))
    best = min(table, key=lambda x: x[0])
    return {"camera": list(best[1]), "calib_frames": len(feats), "calib_score": r(best[0], 3), "kit_model": kit}


def _kit_vec(e):
    e = np.asarray(e, float)
    nh = (len(e) - 3) // 2
    return np.concatenate([e[:nh], e[nh:2 * nh] * 0.5])


def fit_kit_model(embs) -> dict | None:
    """Two outfield kits = the two biggest colour clusters; far-away samples (GKs, referees) are 'other'."""
    from sklearn.cluster import KMeans

    if len(embs) < 20:
        return None
    X = np.array([_kit_vec(e) for e in embs])
    km = KMeans(4, n_init=10, random_state=0).fit(X)
    sizes = np.bincount(km.labels_, minlength=4)
    top2 = list(np.argsort(-sizes)[:2])
    # merge the small clusters into the nearest big one when they are close (lighting variants of a kit)
    centers = [km.cluster_centers_[c] for c in top2]
    lab = np.array([[np.linalg.norm(x - c) for c in centers] for x in X])
    a = lab.argmin(1)
    d = lab.min(1)
    thr = [float(max(3.5 * np.median(d[a == c]), 0.25)) if (a == c).any() else 0.35 for c in (0, 1)]
    lab_med = [np.median(np.array(embs)[a == c][:, -3:], 0).tolist() if (a == c).any() else [128, 128, 128] for c in (0, 1)]
    return {"centers": [c.tolist() for c in centers], "thr": thr, "lab": lab_med, "samples": len(embs),
            "sizes": [int((a == c).sum()) for c in (0, 1)]}


def kit_of(kit, e) -> int:
    """0 / 1 = outfield kit cluster, 2 = other (goalkeeper, referee, unknown)."""
    if kit is None or e is None:
        return 2
    v = _kit_vec(e)
    d = [np.linalg.norm(v - np.array(c)) for c in kit["centers"]]
    k = int(np.argmin(d))
    return k if d[k] <= kit["thr"][k] else 2


# ============================================================================ 7. finalize
KIT_HINTS = {
    "red": ["manchester united", "man utd", "맨유", "맨체스터 유나이티드", "liverpool", "리버풀", "arsenal", "아스널",
            "bayern", "바이에른", "뮌헨", "benfica", "벤피카", "spain", "스페인", "korea", "대한민국", "한국", "portugal",
            "포르투갈", "nottingham", "노팅엄", "southampton", "brentford", "포항", "fc 서울", "fc서울", "salzburg", "잘츠부르크",
            "monaco", "모나코", "leverkusen", "레버쿠젠", "atletico", "아틀레티코", "sevilla", "세비야", "milan", "밀란",
            "canada", "morocco", "모로코", "switzerland", "스위스", "belgium", "벨기에", "denmark", "덴마크", "türkiye", "turkey"],
    "blue": ["chelsea", "첼시", "everton", "에버턴", "leicester", "레스터", "inter", "인테르", "italy", "이탈리아", "france",
             "프랑스", "japan", "일본", "울산", "수원", "brighton", "브라이튼", "porto", "포르투", "schalke", "샬케",
             "hoffenheim", "호펜하임", "lazio", "라치오", "real sociedad", "chile", "칠레", "psg", "파리", "paris"],
    "sky": ["manchester city", "man city", "맨시티", "맨체스터 시티", "napoli", "나폴리", "argentina", "아르헨티나",
            "uruguay", "우루과이", "대구", "coventry", "celta"],
    "white": ["real madrid", "레알", "tottenham", "토트넘", "spurs", "england", "잉글랜드", "germany", "독일", "fulham",
              "풀럼", "leeds", "리즈", "ajax", "아약스", "valencia", "발렌시아", "swansea", "preston", "olympiacos"],
    "yellow": ["dortmund", "도르트문트", "brazil", "브라질", "villarreal", "비야레알", "광주", "fenerbahce", "페네르바체",
               "australia", "호주", "colombia", "콜롬비아", "ecuador", "norwich", "watford", "왓포드", "frankfurt"],
    "green": ["celtic", "셀틱", "전북", "nigeria", "나이지리아", "saudi", "사우디", "mexico", "멕시코", "wolfsburg",
              "볼프스부르크", "sporting", "스포르팅", "betis", "베티스", "werder", "브레멘", "plymouth"],
    "claret": ["aston villa", "아스톤 빌라", "빌라", "west ham", "웨스트햄", "burnley", "번리", "roma", "로마", "barcelona",
               "바르셀로나", "torino", "토리노", "대전"],
    "orange": ["netherlands", "네덜란드", "holland", "강원", "제주", "hull", "blackpool", "valencia away"],
    "black": ["newcastle", "뉴캐슬", "juventus", "유벤투스", "인천", "germany away", "new zealand", "udinese"],
    "purple": ["fiorentina", "피오렌티나", "anderlecht", "real valladolid", "toulouse"],
}


def lab_to_bgr(lab):
    px = np.uint8([[np.clip(lab[:3], 0, 255)]])
    return cv2.cvtColor(px, cv2.COLOR_LAB2BGR)[0, 0]


def color_category(bgr) -> str:
    h, s, v = cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2HSV)[0, 0].astype(float)
    if v < 60:
        return "black"
    if s < 45:
        return "white" if v > 150 else "black"
    hd = h * 2
    if hd < 12 or hd >= 335:
        return "red"
    if hd < 25:
        return "claret" if v < 130 else "orange"
    if hd < 45:
        return "orange"
    if hd < 70:
        return "yellow"
    if hd < 165:
        return "green"
    if hd < 205:
        return "sky"
    if hd < 255:
        return "blue" if v < 200 or s > 120 else "sky"
    if hd < 300:
        return "purple"
    return "claret"


def kit_hint(name: str) -> str | None:
    n = name.lower()
    best = None
    for cat, keys in KIT_HINTS.items():
        for k in keys:
            if k in n and (best is None or len(k) > best[1]):
                best = (cat, len(k))
    return best[0] if best else None


def parse_scoreboard(reads) -> list[list]:
    """OCR tokens -> [t, left, right] (clock tokens removed)."""
    out = []
    for t, toks in reads:
        toks = sorted(toks, key=lambda x: 0)
        text = " ".join(tx for tx, s in toks if s >= 0.5)
        text = re.sub(r"\b\d{1,3}\s*[:'’]\s*\d{2}\b", " ", text)  # clock 45:12 / 90'+3
        m = re.search(r"(?<!\d)(\d{1,2})\s*[-–:|]\s*(\d{1,2})(?!\d)", text)
        if not m:
            digits = re.findall(r"(?<![\d:])\b(\d)\b(?![\d:])", text)
            if len(digits) == 2:
                out.append([t, int(digits[0]), int(digits[1])])
            continue
        out.append([t, int(m.group(1)), int(m.group(2))])
    return out


def audio_rms(video: Path, window) -> list[float]:
    ff = ffmpeg_exe()
    if not ff:
        return []
    cmd = [ff, "-v", "error", "-ss", str(window[0]), "-i", str(video), "-t", str(window[1] - window[0])]
    cmd += ["-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=3600).stdout
    except Exception:
        return []
    a = np.frombuffer(raw, np.int16).astype(np.float32)
    if len(a) < 8000:
        return []
    n = len(a) // 8000
    a = a[: n * 8000].reshape(n, 8000)
    return [r(v, 1) for v in np.sqrt((a ** 2).mean(1))]


def _sig(f):
    """Signature of a wide frame: camera view + where the players stand on the screen."""
    cam = f.get("cam")
    pts = [((p[3] + p[5]) / 2, p[6]) for p in f.get("p", []) if p[7] >= 0.35]
    if not cam or len(pts) < 6:
        return None
    return (round(cam[0]), round(cam[2])), np.array(pts, float)


def _same_picture(a, b, tol=9.0) -> bool:
    if abs(len(a) - len(b)) > max(3, 0.3 * len(a)):
        return False
    d = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    return (d.min(1) <= tol).mean() >= 0.7 and (d.min(0) <= tol).mean() >= 0.7


def earlier_frames(work: Path, match_id: str, meta: dict) -> list[dict]:
    """Wide frames already analysed from the same source video (e.g. the first half when this is the second)."""
    vid = meta.get("video_id")
    out = []
    if not vid:
        return out
    for p in work.glob(f"match_raw_{vid}*.json"):
        if p.name == f"match_raw_{match_id}.json":
            continue
        try:
            m = load_json(p)
        except Exception:
            continue
        off = float(m.get("source_offset_s", 0.0))
        for f in m.get("frames", []):
            if f.get("ty") == "MAIN_WIDE" and f.get("p"):
                out.append(dict(f, t=-1e6 + f["t"] + off))  # always "earlier"
    return out


def mark_repeated_footage(frames, earlier=(), min_gap=15.0) -> dict:
    """Live streams re-show earlier attacks in the same wide angle (no wipe, no camera change). Such a frame
    reproduces an earlier frame's camera view AND the screen positions of its players. Returns {t: t_original}."""
    index = defaultdict(list)
    for f in earlier:
        sg = _sig(f)
        if sg:
            index[sg[0]].append((f["t"], sg[1]))
    hits = {}
    for f in frames:
        if f.get("ty") != "MAIN_WIDE":
            continue
        sg = _sig(f)
        if not sg:
            continue
        (pan, fov), pts = sg
        found = None
        for dp in (-1, 0, 1):
            for df in (-1, 0, 1):
                for t0, q in index.get((pan + dp, fov + df), []):
                    if f["t"] - t0 >= min_gap and _same_picture(pts, q):
                        found = t0
                        break
                if found is not None:
                    break
            if found is not None:
                break
        if found is not None:
            hits[f["t"]] = round(found, 2)
        index[(pan, fov)].append((f["t"], pts))
    # a replay is a run: fill single gaps, drop isolated hits
    ts = [f["t"] for f in frames if f.get("ty") == "MAIN_WIDE"]
    keep = {}
    for i, t in enumerate(ts):
        near = sum(1 for j in range(max(0, i - 2), min(len(ts), i + 3)) if ts[j] in hits)
        if t in hits and near >= 2:
            keep[t] = hits[t]
        elif t not in hits and 0 < i < len(ts) - 1 and ts[i - 1] in hits and ts[i + 1] in hits:
            keep[t] = hits[ts[i - 1]]
    return keep


def finalize(args, work: Path, match_id: str, video: Path, meta: dict, parsed: dict, setup: dict, chunks: list[dict],
             duration: float) -> dict:

    frames = [f for c in chunks for f in c["frames"]]
    frames.sort(key=lambda f: f["t"])
    shots = [s for c in chunks for s in c["shots"]]
    tracks = {}
    for c in chunks:
        tracks.update(c["tracks"])
    # ---- replay sandwich rule: wide shots between two short graphic "wipes" (<1.2 s, little grass) within 45 s
    wipes = [s for s in shots if s["t1"] - s["t0"] < 1.2 and s["type"] != "MAIN_WIDE" and s["green"] < 0.25]
    replay = set()
    for a, b in zip(wipes, wipes[1:]):
        if 2.0 < b["t0"] - a["t1"] < 45.0:
            for s in shots:
                if s["t0"] >= a["t1"] - 0.01 and s["t1"] <= b["t0"] + 0.01:
                    s["type"] = "REPLAY"
                    replay.add(s["id"])
    for f in frames:
        if f["s"] in replay and f["ty"] == "MAIN_WIDE":
            f["ty"] = "REPLAY"
            f.pop("p", None)
            f.pop("b", None)
    # ---- re-broadcast highlights inside the live feed: the same wide picture shown again later
    dup = mark_repeated_footage(frames, earlier_frames(work, match_id, meta))
    for f in frames:
        if f.get("ty") == "MAIN_WIDE" and f["t"] in dup:
            f["ty"] = "REPLAY_DUP"
            f["dup_of"] = dup[f["t"]]
            f.pop("p", None)
            f.pop("b", None)
    # ---- teams: per-detection kit labels from the setup kit model (robust to tracker ID switches)
    kit = setup.get("kit_model")
    teams = {"HOME": {}, "AWAY": {}}
    role = {}
    if kit is not None:
        cl_tracks = {0: [], 1: []}
        for k, v in tracks.items():
            kc = v.get("kc") or [0, 0, 1]
            c = int(np.argmax(kc))
            if c == 2:
                role[k] = "OTHER"
            else:
                role[k] = c
                cl_tracks[c].append(k)
        # per chunk mean x of each cluster -> attack direction (cluster 0)
        chunk_of = lambda tid: int(int(tid) // 100000 // 10000)  # noqa: E731
        nch = len(chunks)
        mean_x = np.full((nch, 2), np.nan)
        for c in (0, 1):
            for ci in range(nch):
                xs = [tracks[k]["mx"] for k in cl_tracks[c] if chunk_of(k) == chunks[ci]["chunk"]]
                ws = [tracks[k]["n"] for k in cl_tracks[c] if chunk_of(k) == chunks[ci]["chunk"]]
                if ws:
                    mean_x[ci, c] = np.average(xs, weights=ws)
        raw_dir = [(1 if mx0 < mx1 else -1) if not (np.isnan(mx0) or np.isnan(mx1)) else 0 for mx0, mx1 in mean_x]
        best = None
        for sgn in (1, -1):
            for s in range(nch + 1):
                pat = [sgn] * s + [-sgn] * (nch - s)
                cost = sum(1 for a, b in zip(raw_dir, pat) if a and a != b) + (0.2 if 0 < s < nch else 0)
                if best is None or cost < best[0]:
                    best = (cost, pat)
        dir0 = best[1]
        # GK / REF among outliers
        for k in [k for k, v in role.items() if v == "OTHER"]:
            tr = tracks[k]
            ci = next((i for i, c in enumerate(chunks) if c["chunk"] == chunk_of(k)), 0)
            if tr["mx"] < 18 or tr["mx"] > 82:
                left_team = 0 if dir0[ci] == 1 else 1  # cluster attacking right defends the left goal
                role[k] = f"GK{left_team if tr['mx'] < 50 else 1 - left_team}"
            else:
                role[k] = "REF"
        bgrs = [lab_to_bgr(np.array(c)) for c in kit["lab"]]
        cats = [color_category(b) for b in bgrs]
        hh, ha = kit_hint(parsed.get("home", "")), kit_hint(parsed.get("away", ""))
        home_c, conf = 0, "low"
        if args.home_color in ("A", "B"):
            home_c, conf = (0 if args.home_color == "A" else 1), "user"
        elif hh and hh in cats and cats.count(hh) == 1:
            home_c, conf = cats.index(hh), "kit_hint"
        elif ha and ha in cats and cats.count(ha) == 1:
            home_c, conf = 1 - cats.index(ha), "kit_hint"
        else:
            sizes = [sum(tracks[k]["n"] for k in cl_tracks[c]) for c in (0, 1)]
            home_c = int(np.argmax(sizes))
        lbl = {home_c: "HOME", 1 - home_c: "AWAY"}
        cluster_to_team = {str(home_c): "HOME", str(1 - home_c): "AWAY"}
        for c in (0, 1):
            b = bgrs[c]
            teams[lbl[c]] = {"cluster": c, "color_hex": "#{:02x}{:02x}{:02x}".format(int(b[2]), int(b[1]), int(b[0])),
                             "color_category": cats[c], "n_tracks": len(cl_tracks[c]),
                             "name": parsed.get("home" if lbl[c] == "HOME" else "away", "")}
        for k, v in role.items():
            if isinstance(v, int):
                tracks[k]["team"] = lbl[v]
            elif v.startswith("GK"):
                tracks[k]["team"] = lbl[int(v[2])]
                tracks[k]["role"] = "GK"
            else:
                tracks[k]["team"] = "REF"
        attack_dir = {"HOME": [d if home_c == 0 else -d for d in dir0], "AWAY": [-d if home_c == 0 else d for d in dir0]}
        mapping_conf = conf
        # GK / REF tracks seen at least twice keep their role; one-off 'other' detections stay unlabelled
    else:
        cluster_to_team = {}
        attack_dir = {"HOME": [1] * len(chunks), "AWAY": [-1] * len(chunks)}
        mapping_conf = "none"
    for k, tr in tracks.items():
        jv = tr.get("jv") or {}
        if jv:
            tot = sum(jv.values())
            num, v = max(jv.items(), key=lambda x: x[1])
            reads = tr.get("ocr_n", 1)
            tr["jersey"] = int(num)
            tr["jersey_conf"] = r(min(1.0, (v / tot) * min(1.0, v / 1.4) * (1.0 if reads >= 2 else 0.8)), 2)
    wide = [f for f in frames if f["ty"] == "MAIN_WIDE"]
    obs = [len([p for p in f.get("p", []) if (len(p) > 8 and p[8] in (0, 1)) or tracks.get(str(p[0]), {}).get("role") == "GK"])
           for f in wide]
    out = {
        "schema": "tactix.match_raw/1", "match_id": match_id, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "meta": dict(meta, parsed=parsed), "video_path": str(video), "duration_s": r(duration, 1),
        "sample_fps": args.fps, "chunk_seconds": args.chunk_min * 60,
        "setup": {k: v for k, v in setup.items() if k != "block"},
        "teams": teams, "team_mapping_confidence": mapping_conf, "cluster_to_team": cluster_to_team,
        "attack_dir": attack_dir, "chunk_ids": [c["chunk"] for c in chunks],
        "shots": shots, "frames": frames, "tracks": tracks,
        "scoreboard_reads": parse_scoreboard([x for c in chunks for x in c["scoreboard"]]),
        "scoreboard_raw": [x for c in chunks for x in c["scoreboard"]][:400],
        "audio_rms_1s": audio_rms(video, args.window),
        "window_start_s": args.window[0], "source_offset_s": args.source_offset,
        "coverage": {
            "sampled_frames": len(frames), "main_wide_frames": len(wide),
            "main_wide_pct": r(100 * len(wide) / max(1, len(frames)), 1),
            "repeated_footage_frames": sum(1 for f in frames if f.get("ty") == "REPLAY_DUP"),
            "avg_observed_players": r(float(np.mean(obs)) if obs else 0.0, 1),
            "frames_ge16_observed": int(sum(1 for o in obs if o >= 16)),
            "ball_detected_pct_in_wide": r(100 * sum(1 for f in wide if "b" in f) / max(1, len(wide)), 1),
            "jersey_tracks": sum(1 for t in tracks.values() if t.get("jersey_conf", 0) >= 0.7),
        },
        "stats": [c["stats"] for c in chunks],
    }
    return out


# ============================================================================ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="YouTube URL")
    src.add_argument("--video", help="local MP4 instead of a URL")
    ap.add_argument("--match-id", help="default: YouTube id or file name")
    ap.add_argument("--workdir", default=str(ROOT / "work"))
    ap.add_argument("--resume", action="store_true", help="skip finished 5-minute chunks")
    ap.add_argument("--fps", type=float, default=3.0)
    ap.add_argument("--chunk-min", type=float, default=5.0)
    ap.add_argument("--max-seconds", type=float, help="only N seconds from --start (dry run)")
    ap.add_argument("--start", help="analyse from this point of the video, e.g. 12:30 or 1:05:00 (skip pre-match)")
    ap.add_argument("--end", help="analyse up to this point of the video, e.g. 2:10:00 (skip ceremonies)")
    ap.add_argument("--imgsz", type=int, default=960, help="ONNX input size (bigger = smaller players found, slower)")
    ap.add_argument("--cookies-browser", default="chrome", help="browser for the bot-check fallback ('' = off)")
    ap.add_argument("--min-green", type=float, default=0.30)
    ap.add_argument("--scoreboard-every", type=float, default=5.0)
    ap.add_argument("--ocr-min-h", type=float, default=0.075, help="min player height (fraction of frame) for OCR")
    ap.add_argument("--ocr-min-sharp", type=float, default=60.0)
    ap.add_argument("--ocr-budget", type=int, default=350, help="max jersey OCR calls per chunk")
    ap.add_argument("--home-color", choices=["A", "B"], help="force colour cluster A/B as HOME (normally automatic)")
    ap.add_argument("--final-score", help="known final score HOME-AWAY, e.g. 2-1 (caps goal detection)")
    args = ap.parse_args(argv)

    work = Path(args.workdir).resolve()
    (work / "checkpoints").mkdir(parents=True, exist_ok=True)
    log("[1/4] 영상 준비")
    video, meta = ingest(args, work)
    match_id = args.match_id or (meta.get("video_id") or safe_id(Path(video).stem))
    sec = section(args)
    if args.max_seconds:
        match_id += f"_t{int(args.max_seconds)}"
    if sec and (sec[0] > 0 or args.end):
        match_id += f"_s{int(sec[0])}"
    parsed = parse_meta(meta)
    if args.final_score:
        a, b = [int(x) for x in re.findall(r"\d+", args.final_score)[:2]]
        parsed["title_score"] = [a, b]
        parsed["final_score_source"] = "user"
    dump_json(work / "meta" / f"{match_id}.json", dict(meta, parsed=parsed), indent=2)
    log(f"  match_id={match_id}  제목='{meta.get('title', '')[:80]}'  팀: {parsed['home'] or '?'} vs {parsed['away'] or '?'}")

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV가 영상을 열지 못했어요: {video}")
    fps_v = cap.get(cv2.CAP_PROP_FPS) or 25.0
    camlib.configure(int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    nfr = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = nfr / fps_v if nfr else float(meta.get("duration") or 0)
    # analysis window in this file's time; a URL section download already starts at the section start
    src_offset = sec[0] if sec else 0.0
    win_a = 0.0 if (args.url or not sec) else sec[0]
    win_b = duration if not sec else min(duration, win_a + (sec[1] - sec[0]))
    args.window = (win_a, win_b)
    args.source_offset = src_offset if args.url else 0.0
    duration = win_b
    log(f"  {cap.get(cv2.CAP_PROP_FRAME_WIDTH):.0f}x{cap.get(cv2.CAP_PROP_FRAME_HEIGHT):.0f} {fps_v:.2f}fps, 분석 길이 {duration / 60:.1f}분")

    setup_path = work / "checkpoints" / f"{match_id}_setup.json"
    log("[2/4] 모델·중계 그래픽·카메라 위치 준비")
    det = Detector(args.imgsz)
    if args.resume and setup_path.exists():
        setup = load_json(setup_path)
    else:
        ov = overlay_setup(cap, nfr, fps_v, args.window)
        cam = calibrate_camera(video, det, ov["block"], args.window)
        W = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        H = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        sb = ov["scoreboard_work"]
        sb_px = None
        if sb:
            sx, sy = W / camlib.WORK_W, H / camlib.WORK_H
            sb_px = [max(0, int(sb[0] * sx) - 4), max(0, int(sb[1] * sy) - 4), int(sb[2] * sx) + 8, int(sb[3] * sy) + 8]
        setup = dict(cam, block=ov["block"].tolist(), overlay_boxes_work=ov["boxes"], scoreboard_px=sb_px,
                     frame_size=[int(W), int(H)], video_fps=fps_v)
        dump_json(setup_path, setup)
    cap.release()
    log(f"  메인 카메라 위치 추정 {setup['camera']} (보정 프레임 {setup.get('calib_frames')}, 점수 {setup.get('calib_score')}), "
        f"스코어보드 영역 {setup.get('scoreboard_px')}")

    ms = MatchState(args, work, match_id, video, setup, det)

    log("[3/4] 5분 청크 단위 트래킹")
    T = args.chunk_min * 60
    n_chunks = max(1, math.ceil((win_b - win_a) / T))
    chunks = []
    for k in range(n_chunks):
        cp = work / "checkpoints" / f"{match_id}_chunk_{k}.json"
        if args.resume and cp.exists():
            try:
                c = load_json(cp)
                if c.get("complete"):
                    log(f"  청크 {k + 1}/{n_chunks} 이미 완료 → 건너뜀")
                    chunks.append(c)
                    continue
            except Exception:
                pass
        t0, t1 = win_a + k * T, min(win_b, win_a + (k + 1) * T)
        tic = time.time()
        c = process_chunk(ms, k, t0, t1, fps_v)
        dump_json(cp, c)
        st = c["stats"]
        log(f"  청크 {k + 1}/{n_chunks} [{t0 / 60:.0f}-{t1 / 60:.1f}분] {time.time() - tic:.0f}s · 메인와이드 {st.get('main_wide', 0)}"
            f" · 검출 {st.get('detected', 0)} · 빠른건너뜀 {st.get('skipped_fast', 0)} · 컷 {st.get('cuts', 0)} · OCR {st.get('ocr_calls', 0)}")
        chunks.append(c)

    log("[4/4] 팀 색 군집·방향·스코어보드·오디오 정리")
    out = finalize(args, work, match_id, video, meta, parsed, setup, chunks, duration)
    path = work / f"match_raw_{match_id}.json"
    dump_json(path, out)
    cov = out["coverage"]
    log(f"완료 → {path}")
    log(f"  메인와이드 {cov['main_wide_pct']}% · 평균 관측 선수 {cov['avg_observed_players']} · 16명+ 프레임 {cov['frames_ge16_observed']}"
        f" · 공 검출 {cov['ball_detected_pct_in_wide']}% · 등번호 확정 트랙 {cov['jersey_tracks']}"
        f" · HOME={out['teams'].get('HOME', {}).get('color_hex')} AWAY={out['teams'].get('AWAY', {}).get('color_hex')}"
        f" (매핑 신뢰도 {out['team_mapping_confidence']})")
    return path


if __name__ == "__main__":
    main()
