"""Parcours complet hors YouTube, sur de fausses pages web : python3 tests/parcours_sites.py

Le vrai yt-dlp lit les pages, le vrai ffmpeg convertit, et le vrai encodeur MP3 tourne dans
le JavaScript de Node (par défaut) ou de WebKit (JSC_ENGINE="swift tests/jsc/moteur.swift").
"""
import array
import cmath
import functools
import http.server
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = {
    "simple": '<title>Ma vidéo</title><video controls><source src="/h264.mp4" type="video/mp4"></video>',
    # Adresse cachée dans un script, comme le font beaucoup de lecteurs.
    "script": '<title>Reportage &amp; suite</title><script>var p = {"file":"http:\\/\\/127.0.0.1:PORT\\/h264.mp4?a=1\\u0026b=2"}</script>',
    "lecteur": '<title>Article</title><iframe src="https://www.googletagmanager.com/x"></iframe><iframe src="/integre"></iframe>',
    "integre": '<title>Lecteur</title><script>player.load("/flux.m3u8")</script>',
    "webm": '<title>Ancien format</title><video src="/vp9.webm"></video>',
    "hevc": '<title>HEVC</title><video src="/hev1.mp4"></video>',
    "deux": '<title>Deux</title><video src="/absente.mp4"></video><video src="/h264.mp4"></video>',
    "muette": '<title>Sans son</title><video src="/muette.mp4"></video>',
    "longue": '<title>Longue</title><video src="/longue.mov"></video>',
    "texte": "<title>Rien</title><p>Pas de vidéo ici.</p>",
}


class Site(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        page = PAGES.get(self.path.strip("/"))
        if page is None:
            return super().do_GET()
        data = page.replace("PORT", str(self.server.server_port)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def make_videos(folder):
    def ffmpeg(*args, seconds=5, rate=25):
        subprocess.check_call(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=640x360:d={seconds}:r={rate}",
                               "-f", "lavfi", "-i", f"sine=440:d={seconds}", "-pix_fmt", "yuv420p", *args], cwd=folder)
    h264 = ("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac")
    ffmpeg(*h264, "h264.mp4")
    ffmpeg(*h264, "-f", "hls", "-hls_time", "1", "-hls_list_size", "0", "flux.m3u8")
    # Son non compressé : le moindre saut dans le MP3 vient alors de la conversion.
    ffmpeg(*h264[:4], "-c:a", "pcm_s16le", "longue.mov", seconds=95, rate=1)
    ffmpeg("-an", *h264[:4], "muette.mp4")
    ffmpeg("-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-c:a", "libopus", "vp9.webm")
    ffmpeg("-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error", "-tag:v", "hev1", "-c:a", "aac", "hev1.mp4")


def streams(path):
    data = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))
    kinds = sorted(f"{s['codec_name']}/{s.get('codec_tag_string', '')}" for s in data["streams"])
    return kinds, round(float(data["format"]["duration"]), 1), data["format"].get("tags", {})


def sound_breaks(path):
    """Instants où le la à 440 Hz des fausses vidéos saute : coupure, reprise décalée ou changement de volume."""
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-ar", "8000", "-ac", "1", "-"])
    sound, wave = array.array("h", raw), [cmath.exp(-2j * cmath.pi * 440 * n / 8000) for n in range(200)]
    # Une valeur par tranche de 25 ms, soit 11 périodes exactes : elle reste la même tant que l'onde continue.
    values = [sum(a * b for a, b in zip(sound[i:i + 200], wave)) for i in range(0, len(sound) - 199, 200)][4:-8]
    normal = values[len(values) // 2]
    assert abs(normal) > 1e4, "pas de son"
    return [round((n + 4) / 40, 2) for n, value in enumerate(values) if abs(value - normal) > abs(normal) / 5]


PHOTOS = ["aac/mp4a", "h264/avc1"]
CASES = [  # page, options, fichier attendu, contenu attendu, ou message d'erreur attendu
    ("simple", [], "videos/Ma vidéo.mp4", PHOTOS),
    ("script", [], "videos/Reportage & suite.mp4", PHOTOS),
    ("lecteur", [], "videos/Article.mp4", PHOTOS),
    ("webm", [], "videos/Ancien format.mp4", PHOTOS),
    ("hevc", [], "videos/HEVC.mp4", ["aac/mp4a", "hevc/hvc1"]),
    ("deux", [], "videos/Deux (2).mp4", PHOTOS),
    ("simple", ["-f", "mp3"], "MP3/Ma vidéo.mp3", ["mp3/[0][0][0][0]"]),
    ("longue", ["-f", "mp3"], "MP3/Longue.mp3", ["mp3/[0][0][0][0]"]),  # plusieurs tranches de 30 secondes
    ("webm", ["-f", "mp3"], "MP3/Ancien format.mp3", ["mp3/[0][0][0][0]"]),
    ("muette", ["-f", "mp3"], None, "pas de son"),
    ("texte", [], None, "Aucune vidéo à télécharger sur cette page"),
    ("nulle-part", [], None, "Vidéo introuvable"),
]


def main():
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "site").mkdir()
        (folder / "jsc").mkdir()
        engine = subprocess.Popen([*shlex.split(os.environ.get("JSC_ENGINE", f"node {ROOT}/tests/jsc/moteur.js")), folder / "jsc"])
        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Site, directory=folder / "site"))
        docs = http.server.ThreadingHTTPServer(("localhost", 0), functools.partial(
            type("Docs", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *_: None}), directory=ROOT / "docs"))
        for server in (site, docs):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        make_videos(folder / "site")
        env = {**os.environ, "PATH": f"{ROOT}/tests/jsc:{os.environ['PATH']}", "JSC_DIR": str(folder / "jsc"),
               "no_proxy": "localhost,127.0.0.1", "PELLICULE_PAUSE": "0", "PYTHONDONTWRITEBYTECODE": "1"}

        def pellicule(home, *args):
            done = subprocess.run([sys.executable, ROOT / "docs/pellicule.py", *args], stdout=subprocess.PIPE, text=True,
                                  env={**env, "PELLICULE_HOME": str(home)}, timeout=120)
            return re.sub(r"\033\[[0-9;]*[mK]", "", done.stdout)

        def check(number, page, extra, expected, content):
            home = folder / f"essai-{number}"
            home.mkdir()
            (home / "moteur").symlink_to(base / "moteur")
            (home / "etat.json").write_text((base / "etat.json").read_text())
            out = pellicule(home, "get", *extra, f"http://127.0.0.1:{site.server_port}/{page}")
            if expected is None:
                assert content in out, (page, extra, out[-600:])
                return f"{page} : {content}"
            assert (home / expected).is_file(), (page, extra, [str(f) for f in home.rglob("*.mp*")], out[-900:])
            kinds, seconds, tags = streams(home / expected)
            length = 95 if page == "longue" else 5
            assert kinds == content and length - 0.1 <= seconds <= length + 0.4, (page, extra, kinds, seconds)
            if "mp3" in extra:
                assert tags["title"] == Path(expected).stem, tags
                assert sound_breaks(home / expected) == [], (page, sound_breaks(home / expected))
            return f"{page} {' '.join(extra)} : {expected}, {kinds}, {seconds} s"

        try:
            base = folder / "base"
            out = pellicule(base, "install", f"http://localhost:{docs.server_port}/pellicule.py")
            assert "Moteur prêt" in out, out
            cases = [(n, *case) for n, case in enumerate(CASES)]
            groups = [[case] for case in cases if "mp3" not in case[2]] + [[case for case in cases if "mp3" in case[2]]]
            with ThreadPoolExecutor(4) as pool:  # a-Shell n'encode qu'un MP3 à la fois
                for lines in pool.map(lambda group: [check(*case) for case in group], groups):
                    print(*lines, sep="\n")
        finally:
            engine.terminate()


if __name__ == "__main__":
    main()
