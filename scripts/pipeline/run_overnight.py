#!/usr/bin/env python3
"""One-click overnight batch: YouTube links (1-5) -> Stage 1 for every match -> Stage 2 across all of them.

    python scripts/pipeline/run_overnight.py "https://youtu.be/AAA" "https://youtu.be/BBB"
    python scripts/pipeline/run_overnight.py --urls-file urls.txt
    python scripts/pipeline/run_overnight.py "https://youtu.be/AAA" --test-seconds 30     # dry run

A local MP4 path works in place of a URL. Every match runs in its own process with --resume, so a crash,
reboot or sleep loses at most one 5-minute chunk: just run the same command again. A match that fails
(download blocked, broken file...) is logged to work/logs/ and the batch moves on to the next one.
When it finishes, open Claude Code in this folder and type:  @scripts/pipeline/03_claude_verify_prompt.md
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def keep_awake(on: bool) -> None:
    """Ask Windows not to sleep while the batch runs (macOS/Linux: use `caffeinate -i` / `systemd-inhibit`)."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("urls", nargs="*", help="YouTube URLs or local MP4 paths (1-5)")
    ap.add_argument("--urls-file", help="text file, one URL per line (# comments allowed)")
    ap.add_argument("--workdir", default=str(ROOT / "work"))
    ap.add_argument("--test-seconds", type=float, help="only the first N seconds of each video (dry run)")
    ap.add_argument("--start", help="same start for every video, e.g. 15:00 (or per line in --urls-file: URL start end)")
    ap.add_argument("--end", help="same end for every video, e.g. 1:55:00")
    ap.add_argument("--fps", type=float, default=3.0)
    ap.add_argument("--imgsz", type=int, default=960)
    ap.add_argument("--focus-team", help="analysed team name (default: the team common to every title)")
    ap.add_argument("--top-n", type=int, default=3)
    ap.add_argument("--cookies-browser", default="chrome")
    ap.add_argument("--skip-stage2", action="store_true")
    ap.add_argument("--final-score", help="known final score HOME-AWAY, e.g. 2-1")
    ap.add_argument("--lineup", help="optional starting-XI JSON (see README)")
    args = ap.parse_args()

    items = list(args.urls)
    if args.urls_file:
        for line in Path(args.urls_file).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                items.append(line)  # "URL [start] [end]" per line
    if not items:
        ap.error("URL을 1개 이상 넣어 주세요.")
    if len(items) > 5:
        print(f"경기는 최대 5개까지 집계해요. 앞의 5개만 처리합니다 ({len(items)}개 입력).")
        items = items[:5]

    work = Path(args.workdir).resolve()
    if os.name == "nt" and not str(work).isascii():
        # OpenCV cannot open videos under non-ASCII (e.g. Korean) Windows paths
        alt = Path(os.environ.get("SystemDrive", "C:") + "\\") / "tactix_work"
        print(f"작업 폴더 경로에 한글이 있어 OpenCV가 영상을 못 열어요 → {alt} 를 대신 씁니다. (--workdir 로 바꿀 수 있음)")
        work = alt
    logs = work / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    summary_log = logs / f"overnight_{stamp}.log"
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

    def say(msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        with open(summary_log, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    keep_awake(True)
    results = []
    t_all = time.time()
    try:
        for i, line in enumerate(items, 1):
            say(f"=== 경기 {i}/{len(items)}: {line}")
            parts = line.split()
            is_file = Path(line).exists()
            item = line if is_file else parts[0]
            start = (parts[1] if len(parts) > 1 and not is_file else None) or args.start
            end = (parts[2] if len(parts) > 2 and not is_file else None) or args.end
            cmd = [sys.executable, str(HERE / "01_ingest_and_track_cpu.py"), "--video" if is_file else "--url", item,
                   "--resume", "--workdir", str(work), "--fps", str(args.fps), "--imgsz", str(args.imgsz),
                   "--cookies-browser", args.cookies_browser]
            if args.test_seconds:
                cmd += ["--max-seconds", str(args.test_seconds)]
            if args.final_score:
                cmd += ["--final-score", args.final_score]
            if start:
                cmd += ["--start", str(start)]
            if end:
                cmd += ["--end", str(end)]
            match_log = logs / f"stage1_{stamp}_{i}.log"
            tic = time.time()
            try:
                with open(match_log, "w", encoding="utf-8") as lf:
                    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                            text=True, encoding="utf-8", errors="replace")
                    for line in proc.stdout:
                        lf.write(line)
                        if line.startswith("[") or "Error" in line or "error" in line:
                            print("   " + line.rstrip(), flush=True)
                    rc = proc.wait()
                ok = rc == 0
            except Exception:
                ok = False
                with open(match_log, "a", encoding="utf-8") as lf:
                    lf.write(traceback.format_exc())
            dur = (time.time() - tic) / 60
            results.append((item, ok, dur, match_log))
            say(f"    {'성공' if ok else '실패 → 다음 경기로 넘어감'} ({dur:.1f}분, 로그 {match_log.name})")

        done = [r for r in results if r[1]]
        if not args.skip_stage2:
            if done or list(work.glob("match_raw_*.json")):
                say("=== Stage 2: 다경기 통합 집계 + 스트립")
                cmd = [sys.executable, str(HERE / "02_aggregate_and_strips.py"), "--workdir", str(work),
                       "--top-n", str(args.top_n)]
                if args.focus_team:
                    cmd += ["--focus-team", args.focus_team]
                if args.lineup:
                    cmd += ["--lineup", args.lineup]
                rc = subprocess.run(cmd, env=env).returncode
                say(f"    Stage 2 {'성공' if rc == 0 else f'실패 (코드 {rc})'}")
            else:
                say("Stage 1이 모두 실패해서 Stage 2를 건너뜀")
    finally:
        keep_awake(False)
    say(f"=== 끝 ({(time.time() - t_all) / 60:.1f}분) · 성공 {sum(1 for r in results if r[1])}/{len(results)}")
    for item, ok, dur, lg in results:
        say(f"    {'OK ' if ok else 'ERR'} {dur:6.1f}분  {item}  ({lg.name})")
    say("다음 단계: 이 폴더에서 Claude Code를 열고  @scripts/pipeline/03_claude_verify_prompt.md  한 줄 입력")
    sys.exit(0 if any(r[1] for r in results) else 1)


if __name__ == "__main__":
    main()
