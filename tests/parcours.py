"""Parcours complet avec un vrai téléchargement YouTube : python3 tests/parcours.py

L'interface fabrique les liens ashell:, un faux a-Shell (un shell avec son propre
dossier personnel) exécute les commandes, et on vérifie la vidéo obtenue.
"""
import functools
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def bare(home):
    """a-Shell n'a pas forcément ces modules : yt-dlp doit s'en passer."""
    folder = home / "sans"
    folder.mkdir()
    for name in ("requests", "urllib3", "curl_cffi", "websockets"):
        (folder / f"{name}.py").write_text("raise ImportError('absent')")
    return str(folder)


def run(url, base, home):
    lines = urllib.parse.unquote(re.sub(r"^ashell:(//)?", "", url)).split("\n")
    for line in lines:
        line = re.sub(r"http://localhost:\d+/pellicule/", base, line)
        line = re.sub(r"ids:\S+", f"ids:{VIDEO}", line).replace("-q 720", "-q 480")
        print("$", line)
        done = subprocess.run(["sh", "-c", line], env={**os.environ, "HOME": str(home), "PYTHONPATH": str(home / "sans")},
                              cwd=home, stdout=subprocess.PIPE, text=True, timeout=150)
        print(done.stdout.split("\r")[-1])
    return done


VIDEO = sys.argv[1] if len(sys.argv) > 1 else "aqz-KE-bpKQ"
server = http.server.ThreadingHTTPServer(
    ("localhost", 0), functools.partial(Quiet, directory=ROOT / "docs"))
threading.Thread(target=server.serve_forever, daemon=True).start()
page = subprocess.run(["node", ROOT / "tests/test_app.js"], env={**os.environ, "PRINT_LINKS": "1"},
                      stdout=subprocess.PIPE, text=True, check=True).stdout
links = json.loads(page.strip().splitlines()[-1])

with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    (home / "Documents").mkdir()
    bare(home)
    base = f"http://localhost:{server.server_port}/"
    assert "Moteur prêt" in run(links["install"], base, home).stdout
    run(links["get"], base, home)
    # Hors iPhone, Photos n'existe pas : la vidéo doit être gardée dans Fichiers.
    [video] = (home / "Documents/Pellicule/videos").glob("*.mp4")
    streams = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", video]))["streams"]
    found = {s["codec_name"]: s for s in streams}
    assert set(found) == {"h264", "aac"}, found.keys()
    assert found["h264"]["codec_tag_string"] == "avc1"
    gap = abs(float(found["h264"]["duration"]) - float(found["aac"]["duration"]))
    assert gap < 0.5, f"image et son décalés de {gap} s"
    subprocess.check_call(["ffmpeg", "-v", "error", "-xerror", "-ss", "60", "-t", "20", "-i", video, "-f", "null", "-"])
    head = video.read_bytes()[:4096]
    assert head.find(b"moov") > 0, "index absent du début du fichier"
    print(f"Parcours complet : {video.name}, {video.stat().st_size / 1e6:.0f} Mo, "
          f"{found['h264']['width']}x{found['h264']['height']}.")
