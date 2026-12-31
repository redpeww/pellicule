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
    # Un lecteur « écouter l'article » ou un fichier abîmé ne cache pas la vidéo.
    "ecouter": '<title>Article lu</title><audio src="/son.mp3"></audio><video src="/h264.mp4"></video>',
    "ecouter-apres": '<title>Article vu</title><video src="/h264.mp4"></video><audio src="/son.mp3"></audio>',
    "son": '<title>Que du son</title><audio src="/son.mp3"></audio>',
    "abime": '<title>Panne</title><video src="/abime.mp4"></video><video src="/h264.mp4"></video><video src="/vp9.webm"></video>',
    "lecteurs": '<title>Deux lecteurs</title><iframe src="/en-panne"></iframe><iframe src="/integre"></iframe>',
    "dossier/relatif": '<title>Relatif</title><script>play({file: "../h264.mp4"})</script>',
    "piege": '<title>Pi&#27;]52;c;cGllZ2U=&#7;ge&#27;[2J</title><video src="/h264.mp4"></video>',
    "lecteur-inconnu": '<title>Lecteur maison</title><iframe src="/texte"></iframe>',
    "hebergeur": '<title>Copie</title><iframe src="https://dood.to/e/5s1wmbdacezb"></iframe>',
    "disparue": '<title>Disparue</title><video src="/absente.mp4"></video>',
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
    ffmpeg("-vn", "-c:a", "libmp3lame", "son.mp3")
    (folder / "abime.mp4").write_bytes(b"pas une video" * 1000)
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
def one(name, video, audio, side=None, ext="mp4", **more):
    return {"format_id": name, "url": f"https://exemple.fr/{name}", "vcodec": video, "acodec": audio, "ext": ext,
            **({"width": side, "height": side * 16 // 9} if side else {}), **more}


# Formats tels que chaque site les présente, puis ce que le moteur doit prendre (1080p, 720p, MP3).
CHOICES = {
    "Instagram": ([one("0", None, None), one("1", None, None), one("v720", "avc1.64001f", "none", 720),
                   one("v1080", "avc1.640028", "none", 1080), one("vp9", "vp09.00.40.08", "none", 1080),
                   one("a", "none", "mp4a.40.5", ext="m4a")], "v1080+a", "v720+a", "a"),
    "Instagram muette": ([one("0", None, "none"), one("v640", "avc1.42c01f", "none", 640)], "v640", "v640", "0"),
    "TikTok": ([one("audio", "none", "aac", ext="m4a"), one("download", "h264", "aac", preference=-2),
                one("h264_540p", "h264", "aac", 576), one("bytevc1_1080p", "h265", "aac", 1080)],
               "bytevc1_1080p", "h264_540p", "h264_540p"),
    "X": ([one("http-832", None, None, 360), one("http-2176", None, None, 720), one("hls-2176", "avc1.4d0020", "none", 720),
           one("hls-audio", "none", "mp4a.40.2")], "hls-2176+hls-audio", "hls-2176+hls-audio", "hls-audio"),
    "YouTube intégrée": ([one("av1", "av01.0.08M.08", "none", 1080), one("vp9", "vp9", "none", 1080, "webm"),
                          one("avc", "avc1.640028", "none", 1080), one("avc720", "avc1.64001f", "none", 720),
                          one("opus", "none", "opus", ext="webm"), one("m4a", "none", "mp4a.40.2", ext="m4a")],
                         "avc+m4a", "avc720+m4a", "m4a"),
    "Wikimedia": ([one("480", "vp9", "opus", 480, "webm"), one("720", "vp9", "opus", 720, "webm"),
                   one("liste", None, None, 1080, "mpd")], "720", "720", "480"),
    # Le moteur propose alors le MP3, puisqu'il n'y a pas d'image.
    "photos avec musique": ([one("audio", "none", "aac", ext="m4a")], "audio", "audio", "audio"),
}


def check_choices(home):
    """Le vrai yt-dlp, avec les réglages du moteur, choisit-il l'image et le son attendus ?"""
    os.environ["PELLICULE_HOME"] = str(home)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "docs"))
    import pellicule
    yt_dlp = pellicule.load_ytdlp()
    for site, (formats, *expected) in CHOICES.items():
        for (quality, audio), wanted in zip(((1080, False), (720, False), (1080, True)), expected):
            job = pellicule.Job("https://exemple.fr/v", quality, audio)
            with yt_dlp.YoutubeDL(pellicule.options(job, pellicule.CLIENTS, pellicule.Quiet())) as ydl:
                info = {"id": "v", "title": "v", "extractor": "x", "webpage_url": job.link, "formats": [dict(f) for f in formats]}
                got = ydl.process_ie_result(info, download=False)["format_id"]
            assert got == wanted, f"{site} {quality} {'MP3' if audio else 'MP4'} : {got} au lieu de {wanted}"
    return f"choix des formats : {', '.join(CHOICES)}"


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
    ("deux", ["-f", "mp3"], "MP3/Deux (2).mp3", ["mp3/[0][0][0][0]"]),
    ("muette", ["-f", "mp3"], None, "pas de son"),
    ("ecouter", [], "videos/Article lu (2).mp4", PHOTOS),
    ("ecouter-apres", [], "videos/Article vu (1).mp4", PHOTOS),
    ("son", [], None, "Ce lien ne contient que du son"),
    ("abime", [], "videos/Panne (2).mp4", PHOTOS),
    ("abime", [], "videos/Panne (3).mp4", PHOTOS),
    ("lecteurs", [], "videos/Deux lecteurs.mp4", PHOTOS),
    ("dossier/relatif", [], "videos/Relatif.mp4", PHOTOS),
    ("piege", [], "videos/Pi ]52;c;cGllZ2U= ge [2J.mp4", PHOTOS),
    ("lecteur-inconnu", [], None, "ne sait pas lire le lecteur intégré"),
    ("hebergeur", [], None, "hébergeur connu pour les copies pirates"),
    ("disparue", [], None, "annonce un fichier vidéo qui n'existe pas"),
    ("texte", [], None, "Aucune vidéo à télécharger sur cette page"),
    ("nulle-part", [], None, "Vidéo introuvable"),
]


TO_REVIEW = {"deux": 2, "abime": 3}  # un son seul à côté d'une vidéo n'est pas compté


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
            out = re.sub(r"\033\[[0-9;]*[mK]", "", done.stdout)
            assert not re.search(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f-\x9f]", out), ascii(out[-600:])
            return out

        def check(number, page, extra, expected, content):
            home = folder / f"essai-{number}"
            home.mkdir()
            (home / "moteur").symlink_to(base / "moteur")
            (home / "etat.json").write_text((base / "etat.json").read_text())
            command = ("get", *extra, f"http://127.0.0.1:{site.server_port}/{page}")
            out = pellicule(home, *command)
            if expected is None:
                assert content in out, (page, extra, out[-600:])
                return f"{page} : {content}"
            assert (home / expected).is_file(), (page, extra, [str(f) for f in home.rglob("*.mp*")], out[-900:])
            # Sans Photos, sur cet ordinateur, chaque vidéo gardée dans Fichiers compte aussi comme « à revoir ».
            if extra and page == "deux":  # à moitié réussie : la relancer ne crée pas de doublon
                assert "1 enregistrée(s), 1 à revoir." in out, out
                out = pellicule(home, *command)
                assert "Déjà rangée : Deux (2)" in out and "0 enregistrée(s), 1 à revoir." in out, out
                assert len(list((home / "MP3").iterdir())) == 1, list((home / "MP3").iterdir())
                out = "Terminé."
            wanted = "Terminé." if extra else f"0 enregistrée(s), {TO_REVIEW.get(page, 1)} à revoir."
            assert wanted in out, (page, extra, wanted, out[-900:])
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
            print(check_choices(base))
            cases = [(n, *case) for n, case in enumerate(CASES)]
            groups = [[case] for case in cases if "mp3" not in case[2]] + [[case for case in cases if "mp3" in case[2]]]
            with ThreadPoolExecutor(4) as pool:  # a-Shell n'encode qu'un MP3 à la fois
                for lines in pool.map(lambda group: [check(*case) for case in group], groups):
                    print(*lines, sep="\n")
        finally:
            engine.terminate()


if __name__ == "__main__":
    main()
