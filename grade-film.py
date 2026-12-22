#!/usr/bin/env python3
"""Build original-source, color-graded H.264 safari scenes for the static demo."""
import concurrent.futures, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HTML = ROOT / "index.html"
OUT = ROOT / "films"
OUT.mkdir(exist_ok=True)
text = HTML.read_text(encoding="utf-8")
match = re.search(r"const clips=(\[.*?\]);const films=", text, re.S)
if not match:
    raise RuntimeError("Approved clip list is missing.")
clips = json.loads(match.group(1))
if len(clips) != 14:
    raise RuntimeError("Expected 14 approved scenes.")
with tempfile.TemporaryDirectory(prefix="masterpiece-ffmpeg-") as deps:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--target", deps, "imageio-ffmpeg==0.6.0"], check=True, timeout=180)
        sys.path.insert(0, deps)
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    grades = {
        "ocean": "eq=brightness=0.035:contrast=1.10:saturation=1.22:gamma=1.04,colorbalance=bs=0.015:gs=0.009:rh=0.015",
        "forest": "eq=brightness=0.042:contrast=1.10:saturation=1.18:gamma=1.07,colorbalance=gs=0.018:rs=-0.008:rh=0.012",
        "gold": "eq=brightness=0.033:contrast=1.12:saturation=1.13:gamma=1.05,colorbalance=rs=0.015:rh=0.030:bh=-0.020"
    }
    def render_scene(c):
        name = f"luxury-{c['original']:02d}-{c['id']}.mp4"
        target = OUT / name
        tmp = OUT / (name + ".tmp.mp4")
        source = c["src"]
        tone = c.get("tone", "gold")
        filt = ("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,"+
                grades.get(tone,grades["gold"])+",unsharp=5:5:0.35:5:5:0.0,format=yuv420p")
        def encode(inp):
            args=[ffmpeg,"-hide_banner","-loglevel","error","-nostdin","-y","-ss","0.5","-i",inp,"-t","10","-an","-vf",filt,"-r","25",
                  "-c:v","libx264","-preset","veryfast","-crf","20","-maxrate","5500k","-bufsize","8000k","-threads","2","-movflags","+faststart",str(tmp)]
            subprocess.run(args,check=True,timeout=180,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            # Reuse the already rendered and verified public assets for the same
            # approved source ID and scene number. New clips are rendered normally.
            previous = "https://masterpiece-tanzania-demo.onrender.com/films/" + name
            try:
                subprocess.run(["curl","-fsSL","--max-time","45",previous,"-o",str(tmp)],check=True,timeout=50,stderr=subprocess.PIPE)
                with tmp.open("rb") as f:
                    header=f.read(32)
                if b"ftyp" not in header or tmp.stat().st_size < 20000:
                    raise RuntimeError("Not a valid cached MP4")
                subprocess.run([ffmpeg,"-v","error","-nostdin","-i",str(tmp),"-frames:v","1","-f","null","-"],check=True,timeout=20,stderr=subprocess.PIPE)
                tmp.replace(target)
                print(f"REUSED EDIT {c['original']:02d} {c['label']}",flush=True)
                return {**c,"source_original":source,"src":"/films/"+name,"tone":"graded","edited":True}
            except Exception:
                tmp.unlink(missing_ok=True)
            # Try range-based remote input first, then a bounded temporary download.
            try:
                encode(source)
            except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
                with tempfile.TemporaryDirectory(prefix="masterpiece-source-") as folder:
                    local = str(Path(folder)/"source.mp4")
                    subprocess.run(["curl","-fsSL","--retry","1","--max-time","120",source,"-o",local],check=True,timeout=135,stderr=subprocess.PIPE)
                    encode(local)
            if not tmp.is_file() or tmp.stat().st_size < 20000:
                raise RuntimeError("empty render")
            tmp.replace(target)
            print(f"EDITED {c['original']:02d} {c['label']} — {target.stat().st_size//1024} KiB",flush=True)
            return {**c,"source_original":source,"src":"/films/"+name,"tone":"graded","edited":True}
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
            print(f"FALLBACK {c['original']:02d} {c['label']}: {type(exc).__name__}",flush=True)
            return {**c,"edited":False}

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(render_scene,clips))
    edited=sum(bool(c.get("edited")) for c in result)
    if edited==0:
        raise RuntimeError("No clips rendered. Keeping previous live deployment.")
    first=result[0]
    poster_path=OUT/"luxury-poster.jpg"
    if first.get("edited"):
        try:
            subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-y","-ss","1","-i",str(ROOT/first["src"].lstrip("/")),"-frames:v","1","-q:v","3",str(poster_path)],check=True,timeout=30)
        except Exception:
            pass

text=text[:match.start(1)]+json.dumps(result,ensure_ascii=False,separators=(",",":"))+text[match.end(1):]
first=result[0]
text=re.sub(r'(<video id="heroFilm"[^>]*data-tone=")[^"]+"',lambda m:m.group(1)+first["tone"]+'"',text,count=1)
text=re.sub(r'(<video id="heroFilm"[^>]*><source src=")[^"]+"',lambda m:m.group(1)+first["src"]+'"',text,count=1)
if poster_path.is_file():
    text=re.sub(r'(<video id="heroFilm"[^>]*poster=")[^"]+"',lambda m:m.group(1)+'/films/luxury-poster.jpg"',text,count=1)
text=text.replace("</style>",'.hero-film[data-tone="graded"]{filter:none}</style>',1)
text=text.replace("Displayed with responsive crop and scene-specific web colour grading.",f"Displayed as short cinema-ready clips. {edited} of 14 scenes were independently color-graded and encoded in Full HD; any remaining scenes retain the original footage and web grading.")
HTML.write_text(text,encoding="utf-8")
(ROOT/"grade-report.json").write_text(json.dumps({"edited":edited,"total":len(result),"scenes":[{"number":c["original"],"label":c["label"],"edited":c.get("edited",False),"src":c["src"]} for c in result]},indent=2),encoding="utf-8")
print(f"CINEMATIC RENDER COMPLETE: {edited}/{len(result)} actual MP4 files",flush=True)
