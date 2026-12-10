"""Codex CLI adapter for registered local videos. No automatic fallback/retry.
Requires an authenticated Codex CLI, ffmpeg, ffprobe on the execution computer.
YouTube ingestion deliberately requires a separate authorized video connector.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def main():
    envelope=json.loads(Path(sys.argv[1]).read_text())
    work=Path(sys.argv[1]).resolve().parent/'codex-work'
    work.mkdir(exist_ok=True)
    sources=[]
    for i,s in enumerate(envelope['config']['sources']):
        if s['kind']!='upload': raise RuntimeError('Use a registered video upload with this adapter')
        length=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',s['local_path']],text=True))
        if s['end_sec']>length+0.05: raise ValueError('Requested range exceeds the video duration')
        target=work/f'clip-{i}.mp4'
        if not target.exists():
            temp=work/f'clip-{i}.partial.mp4'
            subprocess.run(['ffmpeg','-y','-v','error','-ss',str(s['start_sec']),'-i',s['local_path'],'-t',str(s['end_sec']-s['start_sec']),'-an','-c:v','libx264','-preset','ultrafast',str(temp)],check=True,stdout=subprocess.DEVNULL)
            temp.replace(target)
        sources.append({k:v for k,v in s.items() if k not in ('reference','local_path')}|{'file':target.name})
    schema=Path(__file__).resolve().parents[2]/'shared/schemas/tactix_report.schema.json'
    shutil.copyfile(schema,work/'report.schema.json')
    manifest={'schema':envelope['schema'],'config':envelope['config']|{'sources':sources},'rules':envelope['rules'],'checkpoint':envelope['checkpoint'],'requirements':envelope['requirements']}
    (work/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False),encoding='utf-8')
    prompt='''Analyze the soccer footage in this directory. Read manifest.json and report.schema.json.
The files contain ONLY the user-selected half/ranges. Analyze the team and camera type specified.
Use available image/video tools to inspect the footage; never claim observations without inspecting it.
Preserve existing evidence and continue from checkpoint. Never fabricate missing coordinates or metrics.
Write progress atomically to checkpoint.json: completed ranges, evidence timestamps, uncertainties,
remaining tasks and artifact paths. Store only results/evidence, not private chain of thought.
Produce report.json matching report.schema.json, using Korean text. Exclude replay, ads and stoppages.
The requested numerical rules take precedence over generic metrics. If these tools cannot perform the
analysis, explain the limitation in a failure.txt file and do NOT create report.json. Do not access other
videos, execute deployment commands, change settings, or contact other people.'''
    output=work/'report.json'
    output.unlink(missing_ok=True)
    process=subprocess.Popen(['codex','exec','--skip-git-repo-check','--sandbox','workspace-write','-C',str(work),prompt],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    last=None
    while process.poll() is None:
        cp=work/'checkpoint.json'
        if cp.exists():
            try:
                value=json.loads(cp.read_text())
                if isinstance(value,dict) and value!=last:
                    print(json.dumps({'type':'checkpoint','checkpoint':value}),flush=True);last=value
            except (ValueError,OSError):pass
        time.sleep(1)
    if process.returncode or not output.exists(): raise RuntimeError('Codex did not produce a validated report')
    print(json.dumps({'type':'complete','report':json.loads(output.read_text())}),flush=True)

if __name__=='__main__':
    try:main()
    except Exception:
        # Parent records a safe failure and asks the user. Never retry here.
        sys.exit(1)
