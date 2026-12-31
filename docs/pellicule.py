#!/usr/bin/env python3
"""Pellicule : télécharge la vidéo d'un lien et la range dans Photos (iPhone), ou son MP3 dans Fichiers.

Tourne dans a-Shell ou a-Shell mini. Aucun serveur : l'iPhone parle directement
au site (YouTube, X, TikTok, Instagram, page web), puis assemble l'image et le son.

    python3 pellicule.py install [ADRESSE]           prépare le moteur (une seule fois)
    python3 pellicule.py get [-q 720] [-f mp3] LIENS télécharge un ou plusieurs liens
    python3 pellicule.py update [NIVEAU]             met à jour, sauf si ce niveau est déjà là
    python3 pellicule.py                             demande un lien
"""
import base64
import hashlib
import html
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

VERSION = "2.0.1"
LEVEL = 2  # ce que l'écran peut demander : 2 = MP3 et liens de tous les sites
HOME = Path(os.environ.get("PELLICULE_HOME") or Path.home() / "Documents" / "Pellicule")
LIB = HOME / "moteur"
TMP = HOME / "en-cours"
KEPT = HOME / "videos"
MUSIC = HOME / "MP3"
STATE = HOME / "etat.json"
APP = os.environ.get("APPNAME", "a-Shell-mini").replace("-mini", " mini")  # nom affiché par iOS

PACKAGES = ("certifi", "yt-dlp")
UPDATE_EVERY = 3 * 24 * 3600
STALE_AFTER = 2 * 24 * 3600
QUALITIES = (480, 720, 1080)
MOST = 10  # vidéos par lien : une page de profil en contient parfois des centaines

# iPhone : Photos n'accepte que H.264/HEVC + AAC. YouTube fournit le H.264 jusqu'en 1080p.
FORMAT = "bv[vcodec^=avc1]+ba[acodec^=mp4a]/b[vcodec^=avc1][acodec^=mp4a]"
# Ailleurs, certains formats ne disent pas ce qu'ils contiennent. On écarte ceux que Photos refuse à coup
# sûr, et on les prend quand même s'il n'y a rien d'autre : ils seront convertis.
FILE = "[ext!~='^(mpd|m3u8|f4m)$']"  # une vraie vidéo, pas la liste de ses morceaux
PLAYABLE = FILE + "[vcodec!~=?'^(vp|av0?1|theora)'][ext!~='^(webm|ogv)$']"
ANYWHERE = (f"bv*{PLAYABLE}+ba[acodec!~=?'^(opus|vorbis)']/b{PLAYABLE}/bv*{PLAYABLE}+ba"
            f"/bv*{FILE}+ba/b{FILE}/bv*{PLAYABLE}/bv*{FILE}")
# Le format « audio » de TikTok est la musique d'origine, sans la voix : on prend le son de la vidéo.
SOUND = f"ba[acodec^=mp4a]/ba{FILE}[format_id!=audio]/b{FILE}/ba{FILE}"
# Ces clients YouTube donnent des liens directs, sans moteur JavaScript.
# « default » suit les choix de yt-dlp, donc profite de chaque mise à jour.
CLIENTS = ("default", "ios_producer")


class Problem(Exception):
    """Erreur expliquée à l'utilisateur en français."""


class NoPicture(Problem):
    """Le lien ne donne que du son."""


# --------------------------------------------------------------------------
# Affichage
# --------------------------------------------------------------------------

BOLD, DIM, RED, GREEN, YELLOW, END = (
    "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[0m")


def width():
    return max(24, min(shutil.get_terminal_size((44, 20)).columns, 60))


def plain(text):
    """Retire les caractères invisibles : dans un titre piégé, ils commanderaient le terminal."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]+", " ", str(text))


def say(text="", style=""):
    print(f"\r\033[K{style}{plain(text)}{END if style else ''}", flush=True)


def live(text, colors=False):
    """Ligne provisoire, remplacée par la suivante. Le texte doit tenir sur une ligne."""
    print(f"\r\033[K{text if colors else plain(text)}", end="", flush=True)


def shorten(text, size):
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def human_size(n):
    if n >= 1e9:
        return f"{n / 1e9:.1f} Go".replace(".", ",")
    return f"{max(1, round(n / 1e6))} Mo"


# --------------------------------------------------------------------------
# Liens
# --------------------------------------------------------------------------

VIDEO_RE = re.compile(
    r"""(?:youtube(?:-nocookie)?\.com/(?:[^\s"'<>]*?[?&]v=|(?:shorts|live|embed|v|e)/)"""
    r"""|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])""", re.I)
YOUTUBE_RE = re.compile(r"https?://([\w-]+\.)*(youtube(-nocookie)?\.com|youtu\.be)([:/?#]|$)", re.I)
# Deux liens collés l'un à l'autre sont séparés ; un lien passé en paramètre (?u=https://…) reste entier.
URL_RE = re.compile(r"""https?://(?:[=/]https?://|(?!https?://)[^\s"'<>])+""", re.I)
BARE_RE = re.compile(r"(?:^|\s)((?:[a-z0-9-]+\.)+[a-z]{2,}/[^\s\"'<>]+)", re.I)  # adresse tapée sans https://
SITES = {"x.com": "X", "twitter.com": "X", "tiktok.com": "TikTok", "instagram.com": "Instagram"}


def decode(text):
    for _ in range(3):
        decoded = urllib.parse.unquote(text)
        if decoded == text:
            break
        text = decoded
    return text


def video_links(text):
    """Vidéos demandées, dans l'ordre et sans doublon.

    Une vidéo YouTube est désignée par son identifiant (11 signes), les autres par leur adresse.
    """
    if text.startswith("ids:"):
        found = [i for i in text[4:].split(",") if re.fullmatch(r"[A-Za-z0-9_-]{11}", i)]
        return list(dict.fromkeys(found))
    if text.startswith("liens:"):  # envoyés par l'écran, sans signe que le terminal pourrait interpréter
        try:
            text = base64.urlsafe_b64decode(text[6:] + "==").decode()
        except ValueError:
            return []
    if not URL_RE.search(text):
        text = BARE_RE.sub(r" https://\1", decode(text))
    found = []
    for url in URL_RE.findall(text) or [text]:
        ids = VIDEO_RE.findall(decode(url))
        if ids:
            found += ids
        elif not YOUTUBE_RE.match(url):
            url = re.sub(r"[.,;:!?…»]+$", "", url)
            if url.endswith(")") and "(" not in url:
                url = url[:-1]
            if re.match(r"https?://[^/?#\s]+\.[^/?#\s.]+", url, re.I):
                found.append(url)
    return list(dict.fromkeys(found))


def is_youtube(link):
    return "/" not in link


def site_of(link):
    if is_youtube(link):
        return "YouTube"
    host = (urllib.parse.urlsplit(link).hostname or "").removeprefix("www.")
    return next((name for domain, name in SITES.items()
                 if host == domain or host.endswith("." + domain)), host)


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


def check_network(link):
    """Un réseau connecté mais muet se voit ici en 15 secondes, pas après 10 minutes d'essais."""
    youtube, apple = "https://www.youtube.com/generate_204", "https://www.apple.com/library/test/success.html"
    # Un autre site n'est pas interrogé lui-même : certains ignorent les visiteurs inconnus.
    # Un second essai, car une microcoupure ne suffit pas à abandonner ; chez Apple si YouTube peut être bloqué.
    for url, last in ((youtube, False), (youtube if is_youtube(link) else apple, True)):
        try:
            fetch(url, timeout=6)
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

NETWORK = (r"timed out|unable to connect|resolve|nodename|name or service|getaddrinfo|unreachable"
           r"|network is|connection|offline|incompleteread|bytes read|\bssl|certificate")

# (motif dans l'erreur de yt-dlp, explication, vaut-il la peine de réessayer ?)
EXPLANATIONS = (
    (r"\bdrm\b", "Vidéo protégée contre la copie.", False),
    (r"requested format|no video formats|unable to extract|unable to solve|unexpected response|http error 403",
     "{site} a changé quelque chose. Réessaie demain : le moteur se met à jour seul.", True),
    (r"try again later|\b429\b|too many requests",
     "{site} limite ta connexion pour l'instant. Réessaie dans une heure.", True),
    (r"private video", "Vidéo privée : son auteur ne la partage pas.", False),
    (r"members-only|join this channel|available to this channel's members",
     "Vidéo réservée aux membres payants de la chaîne.", False),
    (r"requires payment|purchase|\brent\b", "Vidéo payante.", False),
    (r"confirm your age|age-restricted|inappropriate for some users",
     "Vidéo soumise à une limite d'âge : {site} exige une connexion.", False),
    (r"in your country|geo.?restrict|not made this video available",
     "Vidéo bloquée dans ton pays.", False),
    (r"removed|terminated|no longer available|does not exist", "Vidéo supprimée.", False),
    (r"video unavailable|is not available", "Vidéo introuvable ou bloquée par {site}.", True),
    (r"live event will begin|premieres? in|is upcoming", "Vidéo pas encore diffusée.", False),
    (r"no space left|errno 28", "Plus assez de place sur l'iPhone.", False),
    (r"ffmpeg", "L'assemblage image et son a échoué.", False),
    (r"not a bot", "{site} se méfie de ta connexion. Passe du Wi-Fi à la 4G/5G "
     "(ou l'inverse), puis réessaie.", True),
    (NETWORK,
     "Pas de connexion internet, ou connexion instable. Vérifie le réseau et recommence : "
     "un téléchargement interrompu reprend où il s'était arrêté.", True),
)
# Hors de YouTube, ces explications passent avant les autres.
ELSEWHERE = (
    (r"used for piracy", "La vidéo est chez un hébergeur connu pour les copies pirates. Pellicule ne le prend pas en charge.", False),
    (r"unreadable player", "Pellicule ne sait pas lire le lecteur intégré à cette page.", False),
    (r"unsupported url|no video|not a video|requested format", "Aucune vidéo à télécharger sur cette page.", False),
    (r"log.?in|logged.in|sign.in|authenti|cookies|not authorized|protected tweet",
     "{site} demande un compte pour voir cette vidéo. Pellicule n'en utilise pas.", True),
    (r"\b429\b|too many requests|ip address is blocked", "{site} limite ta connexion. Passe du Wi-Fi à la 4G/5G "
     "(ou l'inverse), ou réessaie dans une heure.", True),
    (r"http error 40[13]|cloudflare|impersonat", "{site} refuse les téléchargements automatiques.", True),
    (r"http error 4(04|10)|video not available", "Vidéo introuvable : elle est supprimée, ou le lien est incomplet.", False),
    (NETWORK, "{site} ne répond pas. Vérifie le lien et ta connexion, puis recommence.", True),
)


def explain(error, site="YouTube"):
    text = re.sub(r"\033\[[0-9;]*m", "", str(error))
    # Ni l'identifiant ni l'adresse de la vidéo ne sont des indices.
    text = re.sub(r"^ERROR:\s*|\[[\w:.+-]+\] \S+: |https?://\S+", "", text)
    for pattern, message, retry in (ELSEWHERE if site != "YouTube" else ()) + EXPLANATIONS:
        if re.search(pattern, text, re.I | re.M):
            return message.replace("{site}", site), retry
    return "Erreur inattendue : " + shorten(text, 200), True


class Quiet:
    """yt-dlp parle beaucoup, en anglais : on n'affiche que nos messages."""

    def __init__(self, site="YouTube"):
        self.site, self.last = site, ""

    def debug(self, message):
        if "Retrying" in message:
            live(shorten(f"{self.site} tarde à répondre, nouvel essai…", width() - 1))
        if os.environ.get("PELLICULE_DEBUG"):
            print(message, file=sys.stderr)

    def error(self, message):
        self.last = message
        self.debug(message)

    info = warning = debug


class Progress:
    """Une seule barre pour l'image et le son."""

    def __init__(self, total=0):
        self.start(total)

    def start(self, total):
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
        live(f"{YELLOW}{'━' * full}{END}{DIM}{'─' * (room - full)}{END}{tail}", colors=True)


class Job:
    """Un lien à télécharger, et ce qui en est déjà fait : un nouvel essai ne recommence pas tout."""

    def __init__(self, link, quality, audio=False):
        self.link, self.quality, self.audio, self.site = link, quality, audio, site_of(link)
        name = link if is_youtube(link) else hashlib.sha256(link.encode()).hexdigest()[:16]
        self.folder = TMP / f"{name}-{'mp3' if audio else quality}"
        self.shown, self.done = set(), set()
        self.found, self.saved, self.refused, self.ignored = 1, 0, 0, 0
        # Vidéos déjà rangées par un passage précédent, interrompu ou réussi à moitié : pas de doublon dans Photos.
        self.record = self.folder / "rangees.txt"
        self.before = set(self.record.read_text().split()) if self.record.is_file() else set()

    def stored(self, key):
        with open(self.record, "a") as record:
            record.write(key + "\n")


def options(job, clients, quiet):
    env_ca = os.environ.get("SSL_CERT_FILE")
    return {
        "format": SOUND if job.audio else FORMAT if is_youtube(job.link) else ANYWHERE,
        "format_sort": [f"res:{480 if job.audio else job.quality}"],
        "playlist_items": f"1:{MOST}",
        "merge_output_format": "mp4",
        "postprocessor_args": {"merger": ["-movflags", "+faststart"]},
        "extractor_args": {"youtube": {"player_client": list(clients)}},
        "compat_opts": {"no-certifi"} if env_ca and os.path.isfile(env_ca) else set(),
        "logger": quiet, "quiet": True, "no_warnings": True, "noprogress": True,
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


def search(ydl, url):
    """Vidéos trouvées à cette adresse : une seule, ou toutes celles d'une publication ou d'une page."""
    ydl.params["ignoreerrors"] = True  # une vidéo illisible ne gâche pas les autres
    try:
        pending = [ydl.extract_info(url, download=False)]
    finally:
        ydl.params["ignoreerrors"] = False
    found = {}
    while pending:
        item = pending.pop(0)
        if item and "entries" in item:
            pending[:0] = item["entries"] or ()
        elif item:  # la même vidéo apparaît parfois deux fois dans une page
            found.setdefault(tuple(part.get("url") for part in item.get("requested_formats") or [item]), item)
    return list(found.values())


def dig(ydl, url, deep=True):
    """Dernier recours pour une page inconnue : un fichier vidéo cité dans son code, ou un lecteur intégré."""
    with ydl.urlopen(url) as reply:
        page = reply.read(5_000_000).decode("utf-8", "replace")
        url = getattr(reply, "url", url)
    page = html.unescape(page.replace("\\/", "/").replace("\\u0026", "&"))
    files = re.findall(r"""["'(]([^\s"'<>()\\]+?\.(?:m3u8|mp4|m4v|mov)(?:\?[^\s"'<>()\\]*)?)["')]""", page)
    files.sort(key=lambda file: (".m3u8" not in file, "/" not in file))  # le flux complet plutôt qu'un extrait
    players = [src for src in re.findall(r"""<iframe[^>]+?src=["']([^"']+)""", page, re.I)
               if not re.search(r"googletagmanager|doubleclick|googlesyndication|recaptcha", src)]
    title = re.search(r"<title[^>]*>([^<]+)", page, re.I)
    quiet, refusal = ydl.params["logger"], ""
    for address in dict.fromkeys([*files[:3], *players[:5]]):
        full = urllib.parse.urljoin(url, address)
        quiet.last = ""
        found = search(ydl, full)
        if "used for piracy" in quiet.last:  # yt-dlp écarte cet hébergeur, on n'insiste pas
            refusal = quiet.last
            continue
        if not found and address in players and deep:
            try:
                found = dig(ydl, full, deep=False)
            except Exception:  # un lecteur en panne ne cache pas les suivants
                continue
        for info in found:
            if title:  # celui de la page, plus parlant que celui du lecteur
                info["title"] = title[1].strip()
        if found:
            return found
    if deep and (refusal or players):
        raise RuntimeError(refusal or "unreadable player")
    return []


def find_videos(ydl, job, quiet):
    if is_youtube(job.link):
        return [ydl.extract_info(f"https://www.youtube.com/watch?v={job.link}", download=False)]
    found = search(ydl, job.link)
    error = quiet.last
    if not found and "Unsupported URL" in error:
        found = dig(ydl, job.link)
    if not found:
        raise RuntimeError(error or "no video")
    if len(found) == 1:  # yt-dlp numérote les vidéos d'une page, même quand il n'y en a qu'une
        found[0]["title"] = re.sub(r" \(1\)$", "", found[0].get("title") or "")
    return found


def fetch_videos(yt_dlp, job, clients):
    """Télécharge les vidéos du lien, une par une. Donne pour chacune (clé, fichier, informations)."""
    job.folder.mkdir(parents=True, exist_ok=True)
    os.utime(job.folder)
    quiet, progress, failures = Quiet(job.site), Progress(), []
    with yt_dlp.YoutubeDL(options(job, clients, quiet)) as ydl:
        ydl.add_progress_hook(progress)
        ydl.add_postprocessor_hook(lambda e: e["status"] == "started" and live(
            "Assemblage image et son…" if e["postprocessor"] == "Merger" else "Préparation…"))
        live("Recherche de la vidéo…")
        found = find_videos(ydl, job, quiet)
        job.found = len(found)
        if len(found) > 1 and not job.shown:
            say(f"{len(found)} éléments dans ce lien" + (f" (maximum {MOST})" if len(found) >= MOST else ""), DIM)
        for info in found:
            # Nom sans espace ni signe spécial : il passe par le terminal d'a-Shell.
            key = job.link if is_youtube(job.link) else hashlib.sha256(
                f"{info.get('extractor')} {info.get('id')}".encode()).hexdigest()[:16]
            if key in job.done:
                continue
            if key in job.before:
                say(f"Déjà rangée : {shorten(info.get('title') or job.site, width() - 15)}", DIM)
                job.done.add(key)
                job.ignored += 1
                continue
            try:
                progress.start(announce(job, key, info))
                ydl.params["outtmpl"]["default"] = str(job.folder / f"{key}.%(ext)s")
                ydl.process_info(info)
            except Exception as exc:  # les autres vidéos du lien ont quand même leur chance
                if not is_youtube(job.link) and re.search(r"HTTP Error 4(04|10)", str(exc)):
                    exc = Problem("La page annonce un fichier vidéo qui n'existe pas. La vraie vidéo est peut-être "
                                  "dans un lecteur que Pellicule ne sait pas lire.")
                failures.append(exc)
                continue
            result = next((f for f in sorted(job.folder.glob(f"{key}.*"))
                           if f.stem == key and f.suffix not in (".part", ".ytdl")), None)
            if not result or (is_youtube(job.link) and not job.audio and not is_mp4(result)):
                for file in job.folder.glob(f"{key}.*"):
                    file.unlink()
                failures.append(Problem("Le fichier obtenu est incomplet. Réessaie."))
                continue
            yield key, result, info
    if failures:  # s'il y en a une qui mérite un nouvel essai, c'est elle qui compte
        raise next((f for f in failures if not isinstance(f, Problem)), failures[0])


def announce(job, key, info):
    """Affiche la vidéo et vérifie qu'elle peut être téléchargée. Renvoie sa taille, si elle est connue."""
    title = info["title"] = info.get("title") or job.site
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise Problem("C'est un direct : attends qu'il soit terminé.")
    parts = info.get("requested_formats") or [info]
    total = sum(p.get("filesize") or p.get("filesize_approx") or 0 for p in parts)
    side = min((d for d in (info.get("width"), info.get("height")) if d), default=None)
    if key not in job.shown:
        say(shorten(" ".join(title.split()), width() - 1), BOLD)
        kind = "MP3" if job.audio else f"{side}p" if side else ""
        say(" · ".join(filter(None, (kind, total and human_size(total)))) or job.site, DIM)
        job.shown.add(key)
    need = total * 2 + 100e6 + (info.get("duration") or 0) * job.audio * PCM_SECOND
    free = shutil.disk_usage(job.folder).free
    if free < need:
        raise Problem(f"Pas assez de place : il faut {human_size(need)}, il reste {human_size(free)}.")
    return total


def run(job):
    """Télécharge et range tout ce que contient un lien.

    En cas d'échec : met yt-dlp à jour, puis essaie d'autres accès à YouTube.
    """
    sound_only, message, tries = None, "", (CLIENTS, CLIENTS, ("default",), ("visionos", "ios"))
    if not is_youtube(job.link):
        tries = tries[:2]
    for attempt, clients in enumerate(tries):
        if attempt:
            live(f"Nouvel essai ({attempt}/{len(tries) - 1})…")
            time.sleep(float(os.environ.get("PELLICULE_PAUSE", 2)))
            if attempt == 1:
                refresh(force=True)
        check_network(job.link)
        try:
            for key, path, info in fetch_videos(load_ytdlp(), job, clients):
                try:
                    kept = store_sound(path, info) if job.audio else store(
                        path if is_youtube(job.link) else fit_for_photos(path), info["title"])
                    job.saved, job.refused = job.saved + kept, job.refused + (not kept)
                    if kept:
                        job.stored(key)
                except NoPicture as exc:  # un lecteur audio à côté de la vidéo n'est pas un échec
                    sound_only = exc
                    job.ignored += 1
                    say("Son seul, ignoré.", DIM)
                except Exception as exc:
                    job.refused += 1
                    say(f"✗ {exc if isinstance(exc, Problem) else explain(exc, job.site)[0]}", RED)
                job.done.add(key)
            if sound_only and not job.saved + job.refused + len(job.before):
                raise sound_only
            return
        except (KeyboardInterrupt, Problem):
            raise
        except Exception as exc:
            message, retry = explain(exc, job.site)
            if not retry:
                break
    raise Problem(message)


# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------

def ffmpeg(*args):
    """Lance ffmpeg et renvoie ce qu'il a écrit."""
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *map(str, args)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if os.environ.get("PELLICULE_DEBUG"):
        print(done.stdout.decode("utf-8", "replace"), file=sys.stderr)
    return done.stdout.decode("utf-8", "replace")


def describe(path):
    """Image et son d'un fichier, tels que ffmpeg les décrit : ("h264 (High) (avc1…", "aac (LC)…")."""
    report = [line for line in ffmpeg("-i", path).splitlines() if "attached pic" not in line]
    return [next((line.split(kind, 1)[1].strip() for line in report if "Stream #" in line and kind in line), "")
            for kind in ("Video:", "Audio:")]


def fit_for_photos(path):
    """Rend le fichier lisible par Photos : MP4, image H.264 ou HEVC, son AAC. Ne convertit que le nécessaire."""
    video, audio = describe(path)
    if not video and audio:
        raise NoPicture("Ce lien ne contient que du son. Choisis Son MP3 pour le garder.")
    if not video:
        path.unlink()  # sinon, un nouvel essai le reprendrait tel quel
        raise Problem("Le fichier donné par le site est illisible.")
    h264 = video.startswith("h264") and re.search(r"yuvj?420p\b", video)
    hevc = video.startswith("hevc") and "yuv420p" in video
    if path.suffix == ".mp4" and (h264 or (hevc and "hvc1" in video)) and (
            not audio or audio.startswith("aac")) and is_mp4(path):
        return path
    side = min(map(int, (re.search(r"\b(\d{2,5})x(\d{2,5})\b", video) or (0, 720, 720)).groups()), default=720)
    if h264 or hevc:
        live("Préparation pour Photos…")
        image = ["-c:v", "copy", *(["-tag:v", "hvc1"] if hevc else [])]
    else:
        say("Format refusé par Photos : conversion, à peu près le temps de la vidéo.", DIM)
        live("Conversion pour Photos…")
        apple = on_ios() or sys.platform == "darwin"
        image = ["-c:v", *(["h264_videotoolbox", "-allow_sw", "1"] if apple else ["libx264"]), "-pix_fmt", "yuv420p",
                 "-b:v", "8M" if side >= 1080 else "5M" if side >= 720 else "2500k"]
    result = path.with_name(path.stem + "-photos.mp4")
    sound = ["-c:a", "copy"] if audio.startswith("aac") else ["-c:a", "aac", "-b:a", "160k"]
    ffmpeg("-i", path, "-map", "0:v:0", *image, *(["-map", "0:a:0", *sound] if audio else []),
           "-movflags", "+faststart", result)
    if not result.is_file() or not is_mp4(result):
        raise Problem("La conversion pour Photos a échoué.")
    path.unlink()
    return result


PCM_SECOND = 44100 * 2 * 2  # octets par seconde de son brut : stéréo, 16 bits
SLICE = 30  # secondes de son par passage dans l'encodeur
MP3_SHA256 = "6979ae5a9f2e37ac804aea1432e40863f46d1df16b3de17f145a2b4f9effb195"


def mp3_encoder():
    """Encodeur MP3 (LAME), téléchargé une seule fois : le ffmpeg d'a-Shell n'en contient pas."""
    path = LIB / f"mp3-{MP3_SHA256[:12]}.js"
    if not path.is_file():
        source = load_state().get("source")
        if not source:
            raise Problem("Encodeur MP3 absent. Réinstalle le moteur depuis Pellicule.")
        data = fetch(urllib.parse.urljoin(source, "mp3.js"), timeout=60)
        if hashlib.sha256(data).hexdigest() != MP3_SHA256:  # il va avec une autre version de ce fichier
            try:
                refresh(force=True)
            except Problem:
                pass
            raise Problem("L'encodeur MP3 a changé." if load_state().get("relancer")
                          else "L'encodeur MP3 reçu n'est pas le bon. Réessaie dans dix minutes.")
        LIB.mkdir(parents=True, exist_ok=True)
        path.with_suffix(".tmp").write_bytes(data)
        path.with_suffix(".tmp").replace(path)
    return path.read_text()


def id3(title, artist):
    """Étiquette ID3v2.3 : titre et auteur."""
    frames = b""
    for name, value in ((b"TIT2", title), (b"TPE1", artist)):
        if value:
            data = b"\x01" + value.encode("utf-16")
            frames += name + len(data).to_bytes(4, "big") + b"\0\0" + data
    size = bytes(len(frames) >> shift & 127 for shift in (21, 14, 7, 0))
    return b"ID3\x03\0\0" + size + frames


def make_mp3(path, title, artist):
    """Convertit en MP3 (192 kb/s) avec le JavaScript d'a-Shell, tranche par tranche."""
    encoder, folder = mp3_encoder(), path.parent
    raw, piece, coded, script = (folder / name for name in ("son.pcm", "tranche.pcm", "tranche.mp3", "tranche.js"))
    live("Préparation du son…")
    ffmpeg("-i", path, "-map", "0:a:0", "-f", "s16le", "-ar", 44100, "-ac", 2, raw)
    size = raw.stat().st_size if raw.is_file() else 0
    if not size:
        raise Problem("Cette vidéo n'a pas de son.")
    result, length = path.with_name(path.stem + "-complet.mp3"), SLICE * PCM_SECOND
    count = -(-size // length)
    with open(raw, "rb") as source, open(result, "wb") as target:
        target.write(id3(title, artist))
        for part in range(count):
            Progress.draw(part / count)
            piece.write_bytes(source.read(length))
            coded.unlink(missing_ok=True)
            job = {"part": part, "last": part == count - 1, "from": str(piece), "to": str(coded)}
            script.write_text((encoder if part == 0 else "") + f"\npelliculeMp3({json.dumps(job)});\n")
            done = subprocess.run(["jsc", str(script), "--silent"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if not coded.is_file() or not coded.stat().st_size:
                raise RuntimeError("jsc : " + shorten(done.stdout.decode("utf-8", "replace").strip(), 150))
            target.write(coded.read_bytes())
    raw.unlink()
    return result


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
    clean = re.sub(r'[\\/:*?"<>|]+', " ", plain(title))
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
    say(reason, RED)
    say("La vidéo est gardée dans l'app Fichiers : " + keep(path, KEPT, name))
    return False


def keep(path, folder, name):
    """Range un fichier dans l'app Fichiers et dit où."""
    folder.mkdir(parents=True, exist_ok=True)
    target = free_path(folder, name)
    shutil.move(str(path), str(target))
    return f"Sur mon iPhone › {APP} › {folder.parent.name} › {folder.name} › {target.name}"


def store_sound(path, info):
    """Range le son en MP3 dans Fichiers : Photos n'accepte pas les fichiers audio."""
    title = " ".join(info["title"].split())
    artist = (info.get("uploader") or "").removesuffix(" - Topic")
    if path.suffix != ".mp3":
        try:
            path = make_mp3(path, title, artist)
        except (KeyboardInterrupt, Problem):
            raise
        except Exception as exc:
            say("La conversion en MP3 a échoué. Je garde le son en M4A, lisible sur iPhone.", YELLOW)
            say(f"Détail technique : {shorten(str(exc), 150)}", DIM)
            if path.suffix != ".m4a":
                ffmpeg("-i", path, "-vn", "-c:a", "aac", "-b:a", "192k", path.with_suffix(".m4a"))
                path = path.with_suffix(".m4a")
    place = keep(path, MUSIC, file_name(title) + path.suffix)
    say("✓ Rangé dans l'app Fichiers", GREEN)
    say(place, DIM)
    return True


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


def cmd_update(level=""):
    if level.isdigit() and int(level) <= LEVEL:  # l'écran vérifie que ce moteur connaît ses demandes
        return 0
    changed = refresh(force=True)
    version = load_ytdlp().version.__version__
    say(f"✓ {'Moteur mis à jour' if changed else 'Moteur déjà à jour'} ({version})", GREEN)
    return 0


def cmd_get(text, quality, audio=False):
    links = video_links(text)
    if not links:
        raise Problem("C'est une playlist. Ouvre une de ses vidéos et copie son lien." if "list=" in text
                      else "Aucun lien de vidéo dans ce texte.")
    clean_leftovers()
    save_state({**load_state(), "relancer": False})
    refresh()
    saved = failed = 0
    for number, link in enumerate(links, 1):
        if len(links) > 1:
            say(f"Lien {number} sur {len(links)}", YELLOW)
        job = Job(link, quality, audio)
        try:
            run(job)
            if not job.refused:  # sinon, relancer le lien reprend le fichier déjà téléchargé
                shutil.rmtree(job.folder, ignore_errors=True)
        except Exception as exc:
            failed += max(1, job.found - job.saved - job.refused - job.ignored)
            say(f"✗ {exc if isinstance(exc, Problem) else explain(exc, job.site)[0]}", RED)
        saved, failed = saved + job.saved, failed + job.refused
        say()
    if failed:
        say(f"{saved} enregistrée(s), {failed} à revoir.", BOLD)
        if load_state().get("relancer"):
            say("Pellicule vient de se mettre à jour : relance les vidéos à revoir.", YELLOW)
        return 1
    say("Terminé." if saved <= 1 else f"Terminé : {saved} {'MP3' if audio else 'vidéos'}.", BOLD)
    shell(f"openurl shareddocuments://{urllib.parse.quote(str(MUSIC.resolve()))}" if audio
          else "openurl photos-redirect://")
    return 0


def main(argv):
    quality, form = 1080, "mp4"
    args = list(argv)
    for flag in ("-q", "-f"):
        if flag not in args:
            continue
        position = args.index(flag)
        value = "".join(args[position + 1:position + 2])
        if flag == "-f":
            if value not in ("mp4", "mp3"):
                raise Problem("Format inconnu. Choix : mp4, mp3.")
            form = value
        else:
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
        return cmd_update(*args[:1])
    if command == "ask":
        args = [input("Colle un lien : ")]
    elif command != "get":
        args.insert(0, command)
    return cmd_get(" ".join(args), quality, form == "mp3")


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
