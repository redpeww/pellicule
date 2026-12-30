#!/usr/bin/env python3
"""Pellicule : télécharge des vidéos YouTube et les range dans Photos (iPhone).

Tourne dans a-Shell ou a-Shell mini. Aucun serveur : l'iPhone parle directement
à YouTube, assemble l'image et le son, puis enregistre la vidéo dans Photos.

    python3 pellicule.py install [ADRESSE]  prépare le moteur (une seule fois)
    python3 pellicule.py get [-q 720] LIENS télécharge un ou plusieurs liens
    python3 pellicule.py update             met à jour yt-dlp
    python3 pellicule.py                    demande un lien
"""
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.1.0"
HOME = Path(os.environ.get("PELLICULE_HOME") or Path.home() / "Documents" / "Pellicule")
LIB = HOME / "moteur"
TMP = HOME / "en-cours"
KEPT = HOME / "videos"
STATE = HOME / "etat.json"
APP = os.environ.get("APPNAME", "a-Shell-mini").replace("-mini", " mini")  # nom affiché par iOS

PACKAGES = ("certifi", "yt-dlp")
UPDATE_EVERY = 3 * 24 * 3600
STALE_AFTER = 2 * 24 * 3600
QUALITIES = (480, 720, 1080)

# iPhone : Photos n'accepte que H.264/HEVC + AAC. YouTube fournit le H.264 jusqu'en 1080p.
FORMAT = "bv[vcodec^=avc1]+ba[acodec^=mp4a]/b[vcodec^=avc1][acodec^=mp4a]"
# Ces clients YouTube donnent des liens directs, sans moteur JavaScript.
# « default » suit les choix de yt-dlp, donc profite de chaque mise à jour.
CLIENTS = ("default", "ios_producer")


class Problem(Exception):
    """Erreur expliquée à l'utilisateur en français."""


# --------------------------------------------------------------------------
# Affichage
# --------------------------------------------------------------------------

BOLD, DIM, RED, GREEN, YELLOW, END = (
    "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[0m")


def width():
    return max(24, min(shutil.get_terminal_size((44, 20)).columns, 60))


def say(text="", style=""):
    print(f"\r\033[K{style}{text}{END if style else ''}", flush=True)


def live(text):
    """Ligne provisoire, remplacée par la suivante. Le texte doit tenir sur une ligne."""
    print(f"\r\033[K{text}", end="", flush=True)


def shorten(text, size):
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def human_size(n):
    if not n:
        return "taille inconnue"
    if n >= 1e9:
        return f"{n / 1e9:.1f} Go".replace(".", ",")
    return f"{max(1, round(n / 1e6))} Mo"


# --------------------------------------------------------------------------
# Liens
# --------------------------------------------------------------------------

VIDEO_RE = re.compile(
    r"""(?:youtube(?:-nocookie)?\.com/(?:[^\s"'<>]*?[?&]v=|(?:shorts|live|embed|v|e)/)"""
    r"""|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])""", re.I)


def video_ids(text):
    """Extrait les identifiants de vidéos, dans l'ordre et sans doublon."""
    if text.startswith("ids:"):
        found = [i for i in text[4:].split(",") if re.fullmatch(r"[A-Za-z0-9_-]{11}", i)]
        return list(dict.fromkeys(found))
    for _ in range(3):
        decoded = urllib.parse.unquote(text)
        if decoded == text:
            break
        text = decoded
    return list(dict.fromkeys(VIDEO_RE.findall(text)))


# --------------------------------------------------------------------------
# Réseau et mises à jour
# --------------------------------------------------------------------------

def ca_files():
    """Fichiers de certificats possibles, du plus sûr au plus générique."""
    env = os.environ.get("SSL_CERT_FILE")
    if env and os.path.isfile(env):
        yield env
    for path in sorted(LIB.glob("certifi-*/certifi/cacert.pem"), reverse=True):
        yield str(path)
    for module in ("certifi", "pip._vendor.certifi"):
        try:
            yield __import__(module, fromlist=["where"]).where()
        except Exception:
            pass
    yield None


def fetch(url, timeout=30):
    error = None
    for cafile in ca_files():
        try:
            context = ssl.create_default_context(cafile=cafile)
            request = urllib.request.Request(url, headers={"User-Agent": f"Pellicule/{VERSION}"})
            with urllib.request.urlopen(request, timeout=timeout, context=context) as reply:
                return reply.read()
        except OSError as exc:  # SSLError, URLError, délai dépassé…
            error = exc
            if not isinstance(getattr(exc, "reason", exc), ssl.SSLError):
                break
    raise Problem(explain(error)[0]) from error


def check_network():
    """Un réseau connecté mais muet se voit ici en 15 secondes, pas après 10 minutes d'essais."""
    for last in (False, True):  # une microcoupure ne suffit pas à abandonner
        try:
            fetch("https://www.youtube.com/generate_204", timeout=6)
            return
        except Problem as problem:
            if isinstance(problem.__cause__, urllib.error.HTTPError):  # une réponse, même mauvaise, suffit
                return
            if last:
                raise
            time.sleep(float(os.environ.get("PELLICULE_PAUSE", 2)))


def load_state():
    try:
        state = json.loads(STATE.read_text())
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    HOME.mkdir(parents=True, exist_ok=True)
    partial = STATE.with_suffix(".tmp")
    partial.write_text(json.dumps(state))
    partial.replace(STATE)


def installed(name):
    """Dossier de la version installée, ou None."""
    version = load_state().get(name)
    path = LIB / f"{name}-{version}"
    return path if version and path.is_dir() else None


def python_allows(spec):
    for part in (spec or "").split(","):
        match = re.fullmatch(r"\s*>=\s*(\d+)\.(\d+)(?:\.\d+)?\s*", part)
        if match and sys.version_info[:2] < tuple(map(int, match.groups())):
            return False
    return True


def update_package(name, again=False):
    """Installe la dernière version depuis PyPI. Renvoie True si quelque chose a changé."""
    meta = json.loads(fetch(f"https://pypi.org/pypi/{name}/json"))
    version = meta["info"]["version"]
    if not python_allows(meta["info"].get("requires_python")):
        raise Problem("Ta version d'a-Shell est trop ancienne. Mets-la à jour dans l'App Store.")
    current = installed(name)
    target = LIB / f"{name}-{version}"
    if current == target and not again:
        return False
    wheel = next((f for f in meta["urls"] if f["filename"].endswith("-none-any.whl")), None)
    if not wheel or not wheel["url"].startswith("https://files.pythonhosted.org/"):
        raise Problem(f"Paquet {name} introuvable.")
    data = fetch(wheel["url"], timeout=120)
    if hashlib.sha256(data).hexdigest() != wheel["digests"]["sha256"]:
        raise Problem(f"Le fichier {name} reçu est abîmé. Réessaie.")
    LIB.mkdir(parents=True, exist_ok=True)
    archive, staging = LIB / f"{name}.whl", LIB / f"{name}.partiel"
    shutil.rmtree(staging, ignore_errors=True)
    archive.write_bytes(data)
    with zipfile.ZipFile(archive) as content:
        content.extractall(staging)
    archive.unlink()
    shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)
    save_state({**load_state(), name: version})
    for old in LIB.glob(f"{name}-*"):
        if old != target:
            shutil.rmtree(old, ignore_errors=True)
    return True


def is_complete(data):
    return data.rstrip().endswith(b"# fin de pellicule.py")


def update_self():
    """Remplace ce fichier par la version en ligne, d'un coup et seulement si elle est complète.

    La nouvelle version sert au prochain lancement.
    """
    source, me = load_state().get("source") or "", Path(__file__).resolve().with_name("pellicule.py")
    if not re.match(r"https://|http://localhost:", source):
        return False
    data = fetch(source, timeout=15)
    if data == me.read_bytes():
        return False
    compile(data, "pellicule.py", "exec")
    if not is_complete(data):
        raise ValueError("fichier incomplet")
    fresh = me.with_suffix(".nouveau")
    fresh.write_bytes(data)
    fresh.replace(me)
    return True


def update_all(again=False):
    try:
        if update_self():
            save_state({**load_state(), "relancer": True})
    except Exception:
        pass  # la version en place continue de marcher
    changed = [name for name in PACKAGES if update_package(name, again)]
    save_state({**load_state(), "verifie": time.time()})
    return bool(changed)


def refresh(force=False, again=False):
    """Met à jour si besoin. Une panne réseau ne bloque pas un moteur déjà installé.

    again=True remplace tous les fichiers, même à version égale (réparation).
    """
    ready = all(installed(name) for name in PACKAGES) and not again
    age = time.time() - load_state().get("verifie", 0)
    if ready and not force and 0 <= age < UPDATE_EVERY:
        return False
    live("Mise à jour du moteur…" if ready else "Installation du moteur…")
    try:
        return update_all(again)
    except Exception as exc:
        if ready:
            return False
        raise exc if isinstance(exc, Problem) else Problem(explain(exc)[0])
    finally:
        live("")


def load_ytdlp(repair=True):
    """Charge la version installée de yt-dlp, même après une mise à jour en cours de route."""
    for name in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "certifi")]:
        del sys.modules[name]
    sys.path[:] = [p for p in sys.path if not p.startswith(str(LIB))]
    sys.path[:0] = [str(path) for path in map(installed, PACKAGES) if path]
    try:
        import yt_dlp
        if not yt_dlp.__file__:  # dossier présent mais vidé
            raise ImportError("yt_dlp incomplet")
    except Exception:  # fichiers abîmés : on les remplace, une fois
        if not repair:
            raise Problem("Le moteur ne démarre pas. Mets a-Shell à jour dans l'App Store.")
        refresh(force=True, again=True)
        return load_ytdlp(repair=False)
    return yt_dlp


# --------------------------------------------------------------------------
# Téléchargement
# --------------------------------------------------------------------------

# (motif dans l'erreur de yt-dlp, explication, vaut-il la peine de réessayer ?)
EXPLANATIONS = (
    (r"requested format|no video formats|unable to extract|http error 403",
     "YouTube a changé quelque chose. Réessaie demain : le moteur se met à jour seul.", True),
    (r"try again later|\b429\b|too many requests",
     "YouTube limite ta connexion pour l'instant. Réessaie dans une heure.", True),
    (r"private video", "Vidéo privée : son auteur ne la partage pas.", False),
    (r"members-only|join this channel|available to this channel's members",
     "Vidéo réservée aux membres payants de la chaîne.", False),
    (r"requires payment|purchase|\brent\b", "Vidéo payante.", False),
    (r"confirm your age|age-restricted|inappropriate for some users",
     "Vidéo soumise à une limite d'âge : YouTube exige une connexion.", False),
    (r"in your country|geo.?restrict|not made this video available",
     "Vidéo bloquée dans ton pays.", False),
    (r"removed|terminated|no longer available|does not exist", "Vidéo supprimée.", False),
    (r"video unavailable|is not available", "Vidéo introuvable ou bloquée par YouTube.", True),
    (r"live event will begin|premieres? in|is upcoming", "Vidéo pas encore diffusée.", False),
    (r"no space left|errno 28", "Plus assez de place sur l'iPhone.", False),
    (r"ffmpeg", "L'assemblage image et son a échoué.", False),
    (r"not a bot", "YouTube se méfie de ta connexion. Passe du Wi-Fi à la 4G/5G "
     "(ou l'inverse), puis réessaie.", True),
    (r"timed out|unable to connect|resolve|nodename|name or service|getaddrinfo|unreachable"
     r"|network is|connection|offline|incompleteread|bytes read|\bssl|certificate",
     "Pas de connexion internet, ou connexion instable. Vérifie le réseau et recommence : "
     "un téléchargement interrompu reprend où il s'était arrêté.", True),
)


def explain(error):
    text = re.sub(r"\033\[[0-9;]*m", "", str(error))
    text = re.sub(r"^ERROR:\s*|\[[\w:+-]+\] [\w-]{11}: ", "", text)  # l'identifiant n'est pas un indice
    for pattern, message, retry in EXPLANATIONS:
        if re.search(pattern, text, re.I | re.M):
            return message, retry
    return "Erreur inattendue : " + shorten(text, 200), True


class Quiet:
    """yt-dlp parle beaucoup, en anglais : on n'affiche que nos messages."""

    def debug(self, message):
        if "Retrying" in message:
            live("YouTube tarde à répondre, nouvel essai…")
        if os.environ.get("PELLICULE_DEBUG"):
            print(message, file=sys.stderr)

    info = warning = error = debug


class Progress:
    """Une seule barre pour l'image et le son."""

    def __init__(self, total):
        self.total, self.finished, self.shown = total, 0, 0.0

    def __call__(self, event):
        if event["status"] == "finished":
            self.finished += event.get("total_bytes") or event.get("downloaded_bytes") or 0
            return
        if event["status"] != "downloading" or time.time() - self.shown < 0.2:
            return
        self.shown = time.time()
        done = self.finished + (event.get("downloaded_bytes") or 0)
        total = max(self.total or self.finished + (
            event.get("total_bytes") or event.get("total_bytes_estimate") or 0), done, 1)
        self.draw(done / total, event.get("speed"))

    @staticmethod
    def draw(ratio, speed=None):
        tail = f" {ratio * 100:3.0f} %"
        if speed:
            tail += f"  {speed / 1e6:.1f} Mo/s".replace(".", ",")
        room = max(6, width() - len(tail) - 2)
        full = round(room * ratio)
        live(f"{YELLOW}{'━' * full}{END}{DIM}{'─' * (room - full)}{END}{tail}")


def options(folder, quality, clients):
    env_ca = os.environ.get("SSL_CERT_FILE")
    return {
        "format": FORMAT,
        "format_sort": [f"res:{quality}"],
        "outtmpl": str(folder / "%(id)s.%(ext)s"),
        "merge_output_format": "mp4",
        "postprocessor_args": {"merger": ["-movflags", "+faststart"]},
        "extractor_args": {"youtube": {"player_client": list(clients)}},
        "compat_opts": {"no-certifi"} if env_ca and os.path.isfile(env_ca) else set(),
        "logger": Quiet(), "quiet": True, "no_warnings": True, "noprogress": True,
        "color": "never", "noplaylist": True, "updatetime": False, "cachedir": False,
        "retries": 10, "fragment_retries": 10, "socket_timeout": 15,
    }


def is_mp4(path):
    """Vérifie que le fichier est un MP4 complet (index et données présents)."""
    seen, size = set(), path.stat().st_size
    with open(path, "rb") as stream:
        position = 0
        while position + 8 <= size:
            stream.seek(position)
            header = stream.read(16)
            length, kind = int.from_bytes(header[:4], "big"), header[4:8]
            if length == 1:
                length = int.from_bytes(header[8:16], "big")
            elif length == 0:
                length = size - position
            if length < 8 or position + length > size:
                return False
            seen.add(kind)
            position += length
    return {b"ftyp", b"moov", b"mdat"} <= seen


def fetch_video(yt_dlp, video_id, quality, clients, shown):
    """Télécharge et assemble une vidéo. Renvoie (fichier, titre)."""
    folder = TMP / f"{video_id}-{quality}"
    folder.mkdir(parents=True, exist_ok=True)
    os.utime(folder)
    with yt_dlp.YoutubeDL(options(folder, quality, clients)) as ydl:
        live("Recherche de la vidéo…")
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        title = info.get("title") or video_id
        if info.get("live_status") in ("is_live", "is_upcoming"):
            raise Problem("C'est un direct : attends qu'il soit terminé.")
        parts = info.get("requested_formats") or [info]
        total = sum(p.get("filesize") or p.get("filesize_approx") or 0 for p in parts)
        side = min((d for d in (info.get("width"), info.get("height")) if d), default=None)
        if video_id not in shown:
            say(shorten(title, width() - 1), BOLD)
            say(f"{f'{side}p · ' if side else ''}{human_size(total)}", DIM)
            shown.add(video_id)
        free = shutil.disk_usage(folder).free
        if total and free < total * 2 + 100e6:
            raise Problem(f"Pas assez de place : il faut {human_size(total * 2 + 100e6)}, "
                          f"il reste {human_size(free)}.")
        progress = Progress(total)
        ydl.add_progress_hook(progress)
        ydl.add_postprocessor_hook(
            lambda e: e["status"] == "started" and live("Assemblage image et son…"))
        ydl.process_info(info)
    result = folder / f"{video_id}.mp4"
    if not result.is_file() or not is_mp4(result):
        shutil.rmtree(folder, ignore_errors=True)
        raise Problem("Le fichier obtenu est incomplet. Réessaie.")
    return result, title


def fetch_with_rescue(video_id, quality):
    """En cas d'échec : met yt-dlp à jour, puis essaie d'autres accès à YouTube."""
    message, shown = "", set()
    for attempt, clients in enumerate((CLIENTS, CLIENTS, ("default",), ("visionos", "ios"))):
        if attempt:
            live(f"Nouvel essai ({attempt}/3)…")
            time.sleep(float(os.environ.get("PELLICULE_PAUSE", 2)))
            if attempt == 1:
                refresh(force=True)
        check_network()
        try:
            return fetch_video(load_ytdlp(), video_id, quality, clients, shown)
        except (KeyboardInterrupt, Problem):
            raise
        except Exception as exc:
            message, retry = explain(exc)
            if not retry:
                break
    raise Problem(message)


# --------------------------------------------------------------------------
# Photos (framework Apple, appelé depuis Python)
# --------------------------------------------------------------------------

def on_ios():
    return sys.platform == "ios" or os.uname().machine.startswith(("iPhone", "iPad", "iPod"))


class Photos:
    ADD_ONLY, VIDEO = 1, 2
    DENIED = (f"iOS refuse l'accès à Photos. Va dans Réglages › Apps › {APP} › Photos "
              "et choisis « Ajout de photos uniquement ».")

    def __init__(self):
        import ctypes
        self.c = c = ctypes
        self.objc = c.CDLL("/usr/lib/libobjc.A.dylib")
        self.system = c.CDLL("/usr/lib/libSystem.B.dylib")
        c.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
        c.CDLL("/System/Library/Frameworks/Photos.framework/Photos")
        self.objc.objc_getClass.restype = self.objc.sel_registerName.restype = c.c_void_p
        self.objc.objc_getClass.argtypes = self.objc.sel_registerName.argtypes = [c.c_char_p]
        self.objc.objc_autoreleasePoolPush.restype = c.c_void_p
        self.objc.objc_autoreleasePoolPop.argtypes = [c.c_void_p]
        self.address = c.cast(self.objc.objc_msgSend, c.c_void_p).value

        class Descriptor(c.Structure):
            _fields_ = [("reserved", c.c_ulong), ("size", c.c_ulong), ("signature", c.c_char_p)]

        class Block(c.Structure):
            _fields_ = [("isa", c.c_void_p), ("flags", c.c_int), ("reserved", c.c_int),
                        ("invoke", c.c_void_p), ("descriptor", c.POINTER(Descriptor))]

        self.Descriptor, self.Block, self.alive = Descriptor, Block, []

    def cls(self, name):
        found = self.objc.objc_getClass(name.encode())
        if not found:
            raise Problem(f"Fonction iOS absente ({name}).")
        return found

    def send(self, target, selector, *args, returns=None, types=()):
        c = self.c
        call = c.CFUNCTYPE(returns or c.c_void_p, c.c_void_p, c.c_void_p, *types)(self.address)
        return call(target, self.objc.sel_registerName(selector.encode()), *args)

    def text(self, value):
        return self.send(self.cls("NSString"), "stringWithUTF8String:", value.encode(),
                         types=[self.c.c_char_p])

    def block(self, function, signature, *types):
        """Construit un bloc Objective-C global à partir d'une fonction Python."""
        c = self.c
        invoke = c.CFUNCTYPE(None, c.c_void_p, *types)(lambda _self, *args: function(*args))
        descriptor = self.Descriptor(0, c.sizeof(self.Block), signature)
        isa = c.addressof(c.c_void_p.in_dll(self.system, "_NSConcreteGlobalBlock"))
        block = self.Block(isa, (1 << 28) | (1 << 30), 0,
                           c.cast(invoke, c.c_void_p).value, c.pointer(descriptor))
        self.alive.append((invoke, descriptor, block))
        return c.addressof(block)

    def silent_block(self, signature):
        """Bloc qui ne fait rien, dans une mémoire jamais libérée.

        iOS peut l'appeler après la fin de Python : il ne doit donc rien appeler en Python.
        """
        c, size = self.c, self.c.sizeof
        self.system.malloc.restype, self.system.malloc.argtypes = c.c_void_p, [c.c_size_t]
        text = self.system.malloc(len(signature) + 1)
        c.memmove(text, signature + b"\0", len(signature) + 1)
        descriptor = self.Descriptor.from_address(self.system.malloc(size(self.Descriptor)))
        descriptor.reserved, descriptor.size = 0, size(self.Block)
        c.c_void_p.from_address(c.addressof(descriptor) + 2 * size(c.c_ulong)).value = text
        block = self.Block.from_address(self.system.malloc(size(self.Block)))
        block.isa = c.addressof(c.c_void_p.in_dll(self.system, "_NSConcreteGlobalBlock"))
        block.flags, block.reserved = (1 << 28) | (1 << 30), 0
        block.invoke = c.cast(self.system.getpid, c.c_void_p).value
        block.descriptor = c.pointer(descriptor)
        return c.addressof(block)

    def status(self):
        return self.send(self.cls("PHPhotoLibrary"), "authorizationStatusForAccessLevel:",
                         self.ADD_ONLY, returns=self.c.c_long, types=[self.c.c_long])

    def request(self):
        c = self.c
        self.send(self.cls("PHPhotoLibrary"), "requestAuthorizationForAccessLevel:handler:",
                  self.ADD_ONLY, self.silent_block(b"v16@?0q8"), types=[c.c_long, c.c_void_p])

    def authorize(self, timeout=180):
        if self.status() == 0:
            say("iOS demande l'accès à Photos : touche « Autoriser ».", YELLOW)
            self.request()
            limit = time.time() + timeout
            while self.status() == 0 and time.time() < limit:
                time.sleep(0.3)
        if self.status() not in (3, 4):
            raise Problem(self.DENIED)

    def save(self, path, name):
        """Déplace la vidéo dans Photos (pas de copie : pas de place perdue)."""
        self.authorize()
        c, failure = self.c, []
        pool = self.objc.objc_autoreleasePoolPush()
        try:
            url = self.send(self.cls("NSURL"), "fileURLWithPath:", self.text(str(path)),
                            types=[c.c_void_p])
            filename = self.text(name)

            def change():
                try:
                    options = self.send(self.send(self.cls("PHAssetResourceCreationOptions"),
                                                  "alloc"), "init")
                    self.send(options, "setShouldMoveFile:", True, types=[c.c_bool])
                    self.send(options, "setOriginalFilename:", filename, types=[c.c_void_p])
                    request = self.send(self.cls("PHAssetCreationRequest"),
                                        "creationRequestForAsset")
                    self.send(request, "setCreationDate:",
                              self.send(self.cls("NSDate"), "date"), types=[c.c_void_p])
                    self.send(request, "addResourceWithType:fileURL:options:", self.VIDEO, url,
                              options, types=[c.c_long, c.c_void_p, c.c_void_p])
                    self.send(options, "release")
                except Exception as exc:
                    failure.append(exc)

            error = c.c_void_p()
            library = self.send(self.cls("PHPhotoLibrary"), "sharedPhotoLibrary")
            saved = self.send(library, "performChangesAndWait:error:",
                              self.block(change, b"v8@?0"), c.byref(error),
                              returns=c.c_bool, types=[c.c_void_p, c.c_void_p])
            if failure:
                raise failure[0]
            if not saved:
                detail = "raison inconnue"
                if error.value:
                    text = self.send(error.value, "localizedDescription")
                    detail = self.send(text, "UTF8String", returns=c.c_char_p).decode()
                raise Problem(f"Photos a refusé la vidéo : {detail}")
        finally:
            self.objc.objc_autoreleasePoolPop(pool)


def free_path(folder, name):
    """Chemin libre : deux vidéos de même titre ne s'écrasent pas."""
    path, number = folder / name, 2
    while path.exists():
        path = folder / f"{Path(name).stem} {number}{Path(name).suffix}"
        number += 1
    return path


def file_name(title):
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title)
    return re.sub(r"\s+", " ", clean).strip(" .")[:80] or "video"


def store(path, title):
    """Range la vidéo dans Photos. En cas de refus, elle reste dans Fichiers."""
    name = file_name(title) + ".mp4"
    reason = "Photos n'existe que sur iPhone."
    if on_ios():
        if not load_state().get("photos"):
            say("La première fois, Photos peut mettre quelques minutes : reste ici.", DIM)
        live("Enregistrement dans Photos…")
        try:
            Photos().save(path, name)
            save_state({**load_state(), "photos": True})
            say("✓ Enregistrée dans Photos", GREEN)
            return True
        except Problem as exc:
            reason = str(exc)
        except Exception as exc:
            reason = explain(exc)[0]
    KEPT.mkdir(parents=True, exist_ok=True)
    target = free_path(KEPT, name)
    shutil.move(str(path), str(target))
    say(reason, RED)
    say(f"La vidéo est gardée dans l'app Fichiers : Sur mon iPhone › {APP} › "
        f"{KEPT.parent.name} › {KEPT.name} › {target.name}")
    return False


# --------------------------------------------------------------------------
# Commandes
# --------------------------------------------------------------------------

def shell(command):
    """Commande interne d'a-Shell (sans effet ailleurs)."""
    if on_ios():
        os.system(command)


def clean_leftovers():
    if TMP.is_dir():
        for folder in TMP.iterdir():
            if time.time() - folder.stat().st_mtime > STALE_AFTER:
                shutil.rmtree(folder, ignore_errors=True)


def ffmpeg_works():
    try:
        done = subprocess.run(["ffmpeg", "-version"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=60)
        return b"ffmpeg version" in done.stdout
    except Exception:
        return False


def cmd_install(source=""):
    # Téléchargé à côté, ce fichier prend la place de l'ancien seulement s'il est arrivé entier.
    me = Path(__file__).resolve()
    if me.name != "pellicule.py":
        if not is_complete(me.read_bytes()):
            raise Problem("Téléchargement coupé. Vérifie ta connexion et recommence.")
        me.replace(me.with_name("pellicule.py"))
    if source:
        save_state({**load_state(), "source": source})
    say("Pellicule — préparation", BOLD)
    say("Environ 30 secondes, une seule fois.", DIM)
    refresh(force=True, again=True)
    engine = load_ytdlp(repair=False)
    say(f"✓ Moteur yt-dlp {engine.version.__version__}", GREEN)
    if ffmpeg_works():
        say("✓ Assemblage image et son", GREEN)
    else:
        say("? ffmpeg ne répond pas. Si un téléchargement échoue à l'assemblage, "
            f"mets {APP} à jour dans l'App Store.", YELLOW)
    if on_ios():
        Photos().authorize()
        say("✓ Accès à Photos", GREEN)
    say()
    say("Moteur prêt. Retourne dans Pellicule.", BOLD)
    return 0


def cmd_update():
    changed = refresh(force=True)
    version = load_ytdlp().version.__version__
    say(f"✓ {'Moteur mis à jour' if changed else 'Moteur déjà à jour'} ({version})", GREEN)
    return 0


def cmd_get(text, quality):
    ids = video_ids(text)
    if not ids:
        raise Problem("Aucune vidéo YouTube dans ce lien." + (
            " Pour une playlist, ouvre une vidéo et copie son lien." if "list=" in text else ""))
    clean_leftovers()
    save_state({**load_state(), "relancer": False})
    refresh()
    saved = failed = 0
    for number, video_id in enumerate(ids, 1):
        if len(ids) > 1:
            say(f"Vidéo {number} sur {len(ids)}", YELLOW)
        try:
            path, title = fetch_with_rescue(video_id, quality)
            if store(path, title):
                saved += 1
            else:
                failed += 1
            shutil.rmtree(path.parent, ignore_errors=True)
        except Exception as exc:
            failed += 1
            say(f"✗ {exc if isinstance(exc, Problem) else explain(exc)[0]}", RED)
        say()
    if failed:
        say(f"{saved} enregistrée(s), {failed} à revoir.", BOLD)
        if load_state().get("relancer"):
            say("Pellicule vient de se mettre à jour : relance les vidéos à revoir.", YELLOW)
        return 1
    say("Terminé." if saved == 1 else f"Terminé : {saved} vidéos.", BOLD)
    shell("openurl photos-redirect://")
    return 0


def main(argv):
    quality = 1080
    args = list(argv)
    if "-q" in args:
        position = args.index("-q")
        value = "".join(args[position + 1:position + 2])
        if not value.isdigit() or int(value) not in QUALITIES:
            raise Problem(f"Qualité inconnue. Choix : {', '.join(map(str, QUALITIES))}.")
        quality = int(value)
        del args[position:position + 2]
    command = args.pop(0) if args else "ask"
    if command != "ask":
        shell("hideKeyboard")
    if command == "install":
        return cmd_install(*args[:1])
    if command == "update":
        return cmd_update()
    if command == "get":
        return cmd_get(" ".join(args), quality)
    if command == "ask":
        return cmd_get(input("Colle un lien YouTube : "), quality)
    return cmd_get(" ".join([command, *args]), quality)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Problem as problem:
        say(f"✗ {problem}", RED)
        sys.exit(1)
    except KeyboardInterrupt:
        say("Arrêté. Relance le même lien pour reprendre.", YELLOW)
        sys.exit(130)
    except Exception as unexpected:
        say(f"✗ {explain(unexpected)[0]}", RED)
        sys.exit(1)

# fin de pellicule.py
