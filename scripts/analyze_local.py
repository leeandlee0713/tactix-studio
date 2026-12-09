#!/usr/bin/env python3
"""TactiX local analysis: YouTube link or MP4 -> raw_analysis.json (free, runs on your own PC or Colab).

    python scripts/analyze_local.py --video match.mp4 --camera broadcast --team-name "우리팀" --opponent "상대팀"
    python scripts/analyze_local.py --url "https://youtu.be/..." --start 0 --end 600 --camera tactical

Steps (all free and open source):
  1. yt-dlp + FFmpeg download the chosen section of a YouTube video (or use your MP4 as it is)
  2. the TactiX broadcast pipeline: wide-shot filter, line/keypoint camera model with smoothing (homography),
     player/ball detection (YOLOX or RT-DETR ONNX, OpenCV fallback; Ultralytics YOLO optional, local only),
     ByteTrack tracking, shirt-colour teams -> pitch coordinates per frame
  3. the report builder: phases and thirds, average shapes, nearest formations, 8-12 s episodes clustered
     into recurring patterns -> raw_analysis.json
Then give raw_analysis.json and scripts/llm_prompt_template.md to Claude or ChatGPT, check the answer with
scripts/validate_report.py and open tactix_report.json in the TactiX report viewer.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def log(msg: str) -> None:
    print(msg, flush=True)


def download_youtube(url: str, start: float | None, end: float | None, out_dir: Path, max_height: int) -> Path:
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg가 필요해요. Windows: winget install ffmpeg / macOS: brew install ffmpeg / Colab: 이미 설치됨")
    out = out_dir / "source.mp4"
    cmd = [sys.executable, "-m", "yt_dlp", "-f", f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/b[height<={max_height}]/b",
           "--merge-output-format", "mp4", "-o", str(out), "--force-overwrites", "--no-playlist"]
    if start is not None or end is not None:
        s = 0 if start is None else start
        e = "inf" if end is None else end
        cmd += ["--download-sections", f"*{s}-{e}", "--force-keyframes-at-cuts"]
    cmd.append(url)
    log(f"[1/3] 유튜브 구간 받는 중: {url}")
    r = subprocess.run(cmd)
    if r.returncode != 0 or not out.exists():
        sys.exit("유튜브에서 영상을 받지 못했어요. `python -m pip install -U yt-dlp`로 업데이트하거나, 영상을 MP4로 받아 --video로 넣어 주세요.")
    return out


def make_detector(kind: str, model: str | None, conf: float):
    if kind == "ultralytics":
        # Ultralytics YOLO is AGPL-3.0: fine on your own computer, never bundled into the TactiX app (SPEC 3.2).
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError:
            sys.exit("--detector ultralytics 는 `pip install ultralytics` 가 필요해요 (AGPL-3.0, 내 컴퓨터 전용).")
        from app.vision.detectors.base import BaseDetector, Detection

        yolo = YOLO(model or "yolo11s.pt")

        class UltralyticsDetector(BaseDetector):
            name = "ultralytics-local"

            def detect(self, bgr):
                res = yolo.predict(bgr, conf=conf, classes=[0, 32], verbose=False)[0]
                out = []
                for (x1, y1, x2, y2), c, k in zip(res.boxes.xyxy.tolist(), res.boxes.conf.tolist(), res.boxes.cls.tolist()):
                    out.append(Detection(x1, y1, x2, y2, float(c), "ball" if int(k) == 32 else "player"))
                return out

        return UltralyticsDetector()
    if kind == "yolox":
        from app.vision.detectors.yolox import YOLOXDetector

        return YOLOXDetector(Path(model) if model else None, conf_thresh=conf)
    from app.vision.detectors.rtdetr import RTDETRDetector

    return RTDETRDetector(model_path=Path(model) if model else None, conf_thresh=conf)


def keyframe_grabber(video: Path, out_dir: Path):
    import cv2

    kdir = out_dir / "keyframes"
    kdir.mkdir(parents=True, exist_ok=True)

    def grab(t: float, name: str) -> str | None:
        cap = cv2.VideoCapture(str(video))
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000.0)
        ok, img = cap.read()
        cap.release()
        if not ok:
            return None
        h, w = img.shape[:2]
        if w > 960:
            img = cv2.resize(img, (960, int(h * 960 / w)))
        p = kdir / f"{name}.jpg"
        cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 82])
        return f"keyframes/{p.name}"

    return grab


def main() -> None:
    ap = argparse.ArgumentParser(description="유튜브 링크나 MP4에서 raw_analysis.json을 만듭니다 (무료, 로컬/Colab).")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="유튜브 링크")
    src.add_argument("--video", type=Path, help="내 컴퓨터의 MP4/MOV 파일")
    src.add_argument("--from-chunks", type=Path, help="이미 분석한 폴더(broadcast/meta.json)를 다시 사용 (영상 분석 건너뜀)")
    ap.add_argument("--start", type=float, default=None, help="유튜브 구간 시작(초)")
    ap.add_argument("--end", type=float, default=None, help="유튜브 구간 끝(초)")
    ap.add_argument("--fps", type=float, default=5.0, help="초당 분석 프레임 (기본 5)")
    ap.add_argument("--camera", choices=["broadcast", "tactical"], default="broadcast", help="broadcast = 일반 TV 중계, tactical = 전술캠(경기장 전체가 보임)")
    ap.add_argument("--team", choices=["home", "away"], default="home", help="분석할 팀: home = 셔츠 색 군집 첫 번째 팀 (결과의 meta 색으로 확인)")
    ap.add_argument("--team-name", default="우리팀")
    ap.add_argument("--opponent", default="상대팀")
    ap.add_argument("--home-formation", default="4-3-3", help="화면 밖 선수 추정에 쓰는 기본 포메이션")
    ap.add_argument("--away-formation", default="4-3-3")
    ap.add_argument("--second-half-start", type=float, default=None, help="후반 시작 시각(초), 진영 교체 계산용")
    ap.add_argument("--min-players", type=int, default=None, help="평균 배치에 쓸 프레임의 최소 관측 선수 수 (기본: 중계 16, 전술캠 0)")
    ap.add_argument("--patterns", type=int, default=3, help="카테고리별 대표 패턴 수 (기본 3)")
    ap.add_argument("--detector", choices=["opencv", "rtdetr", "yolox", "ultralytics"], default="opencv",
                    help="opencv = 설치 없이 동작하는 대체 검출기, rtdetr/yolox = ONNX 모델(--model), ultralytics = YOLO11 (AGPL, 내 컴퓨터 전용)")
    ap.add_argument("--model", default=None, help="검출 모델 파일 (.onnx 또는 ultralytics .pt)")
    ap.add_argument("--conf", type=float, default=0.3)
    ap.add_argument("--max-height", type=int, default=720, help="유튜브 다운로드 최대 해상도")
    ap.add_argument("--no-keyframes", action="store_true", help="대표 장면 이미지 저장 안 함")
    ap.add_argument("--out", type=Path, default=Path("tactix_out"), help="결과 폴더 (기본 ./tactix_out)")
    a = ap.parse_args()

    from app.report.build import ReportOptions, build_raw_analysis, load_broadcast_dir

    a.out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    video: Path | None = None
    camera_type = "tactical_cam" if a.camera == "tactical" else "broadcast"

    if a.from_chunks:
        job_dir = a.from_chunks
        source = str(job_dir)
    else:
        if a.url:
            video = download_youtube(a.url, a.start, a.end, a.out, a.max_height)
            source = a.url
        else:
            video = a.video
            if not video.exists():
                sys.exit(f"영상 파일이 없어요: {video}")
            source = video.name
        from app.broadcast.pipeline import BroadcastOptions, run_broadcast

        job_dir = a.out / "job"
        log(f"[2/3] 영상 분석 중 ({'전술캠' if camera_type == 'tactical_cam' else '중계화면'}, {a.fps:g} fps, 검출기 {a.detector})")

        def progress(stage: str, prog: float, chunk: int, total: int, msg: str) -> None:
            sys.stdout.write(f"\r      [{stage:9s}] {prog * 100:5.1f}%  {msg[:50]:50s}")
            sys.stdout.flush()

        meta = run_broadcast(
            video, job_dir, video.stem,
            BroadcastOptions(
                mode="tactical_cam" if camera_type == "tactical_cam" else "broadcast_90m",
                sample_fps=a.fps, home_formation=a.home_formation, away_formation=a.away_formation,
                second_half_start=a.second_half_start, title=a.team_name,
                detector=make_detector(a.detector, a.model, a.conf),
            ),
            progress,
        )
        print()
        s = meta.get("summary", {})
        log(f"      와이드 샷 {s.get('main_wide_ratio', 0):.0%} · 관측 선수 비율 {s.get('observed_ratio', 0)} · 경기장 정합 신뢰도 {s.get('mean_homography_confidence', 0)}")

    log("[3/3] 국면·서드 태깅, 평균 배치, 포메이션 매칭, 패턴 군집화 중")
    meta, frames = load_broadcast_dir(job_dir)
    if not frames:
        sys.exit("분석된 프레임이 없어요. --camera 옵션과 영상(경기장이 넓게 보이는 장면)을 확인해 주세요.")
    opts = ReportOptions(
        team=a.team, team_name=a.team_name, opponent=a.opponent, video_source=source, camera_type=camera_type,
        min_players=a.min_players, n_patterns=a.patterns,
        keyframe_grabber=None if (a.no_keyframes or video is None) else keyframe_grabber(video, a.out),
    )
    raw = build_raw_analysis(meta, frames, opts)
    out = a.out / "raw_analysis.json"
    out.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    from app.report.merge import slim_for_llm

    slim = a.out / "llm_input.json"
    slim.write_text(json.dumps(slim_for_llm(raw), ensure_ascii=False, indent=1), encoding="utf-8")

    facts = raw["analysis_facts"]
    n_pat = sum(len(v) for v in raw["layer3_patterns"].values())
    log(f"\n완료 ({time.monotonic() - t0:.0f}초): {out}")
    log(f"  분석 {raw['meta']['analyzed_minutes']}분 · 화면 속 선수 평균 {raw['meta']['avg_observed_players']}명 · 국면 프레임 {facts['phase_frames']}")
    log(f"  공격 시 {raw['layer2_avg_shapes']['in_possession_all']['closest_formation'] or '-'} · 수비 시 {raw['layer2_avg_shapes']['out_of_possession_all']['closest_formation'] or '-'} · 패턴 {n_pat}개")
    for w in facts.get("quality", {}).get("warnings", []):
        log(f"  주의: {w}")
    log(f"  LLM용 요약본: {slim} ({slim.stat().st_size // 1024} KB, 애니메이션 프레임 제외)")
    log("\n다음 단계 (scripts/llm_prompt_template.md 참고):")
    log(f"  A) Claude Code: 프롬프트 템플릿의 'Claude Code용' 부분을 붙여 넣으면 {out.name} 에서 tactix_report.json 을 바로 만듭니다.")
    log(f"  B) ChatGPT·Claude 채팅: {slim.name} 와 '채팅용' 프롬프트를 넣고 받은 답을 llm_patch.json 으로 저장한 뒤")
    log(f"     python scripts/validate_report.py --raw {out} --patch llm_patch.json --out tactix_report.json")
    log("  그다음 TactiX Studio → [전술 리포트 뷰어]에 tactix_report.json 을 끌어 놓으세요.")


if __name__ == "__main__":
    main()
