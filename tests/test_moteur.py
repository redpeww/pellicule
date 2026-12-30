"""Tests hors ligne du moteur : python3 -m unittest discover tests"""
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
os.environ.update(PELLICULE_HOME=tempfile.mkdtemp(), PELLICULE_PAUSE="0")
sys.path.insert(0, str(ROOT / "docs"))
import pellicule as p  # noqa: E402

VIDEO = "abcdefghijk"


def wheel(name, version):
    package = name.replace("-", "_")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(f"{package}/__init__.py", f"V = '{version}'\n")
    return buffer.getvalue()


class PyPI:
    """Faux PyPI, avec une version par paquet."""

    def __init__(self, version="1.0", python=">=3.11", damaged=False):
        self.version, self.python, self.damaged, self.calls = version, python, damaged, 0

    def __call__(self, url, timeout=0):
        self.calls += 1
        name = url.split("/")[4 if "pypi.org" in url else 3]
        data = wheel(name, self.version)
        if url.startswith("https://files.pythonhosted.org/"):
            return data + b"x" * self.damaged
        return json.dumps({
            "info": {"version": self.version, "requires_python": self.python},
            "urls": [{"filename": "a.tar.gz", "url": "https://files.pythonhosted.org/no"},
                     {"filename": "a-py3-none-any.whl", "url": f"https://files.pythonhosted.org/{name}",
                      "digests": {"sha256": hashlib.sha256(data).hexdigest()}}]}).encode()


def mp4(*kinds):
    return b"".join((8 + 4).to_bytes(4, "big") + k + b"data" for k in kinds)


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name) / "Pellicule"
        for name, value in dict(HOME=home, LIB=home / "moteur", TMP=home / "en-cours",
                                KEPT=home / "videos", MUSIC=home / "MP3", STATE=home / "etat.json").items():
            patcher = mock.patch.object(p, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.out = io.StringIO()
        capture = redirect_stdout(self.out)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    def patch(self, name, value):
        patcher = mock.patch.object(p, name, value)
        self.addCleanup(patcher.stop)
        return patcher.start()


class Links(unittest.TestCase):
    def test_shared_cases(self):
        for text, expected in json.loads((ROOT / "tests/liens.json").read_text()):
            with self.subTest(text):
                self.assertEqual(p.video_links(text), expected)

    def test_ids_from_the_app(self):
        self.assertEqual(p.video_links("ids:-abcDEF_123,abcdefghijk,abcdefghijk,;rm -rf ~"),
                         ["-abcDEF_123", VIDEO])
        links = "https://youtu.be/abcdefghijk\nhttps://x.com/é/status/1?a=;b\nfile:///etc/passwd"
        for padding in ("", "="):
            sent = "liens:" + base64.urlsafe_b64encode(links.encode()).decode().rstrip("=") + padding
            self.assertEqual(p.video_links(sent), [VIDEO, "https://x.com/é/status/1?a=;b"])
        for damaged in ("liens:", "liens:a", "liens:/w", "liens:éé"):
            self.assertEqual(p.video_links(damaged), [])

    def test_site_names(self):
        for link, name in ((VIDEO, "YouTube"), ("https://mobile.twitter.com/a/status/1", "X"), ("https://vm.tiktok.com/a", "TikTok"),
                           ("https://www.instagram.com/p/a", "Instagram"), ("https://www.netflix.com/a", "netflix.com")):
            self.assertEqual(p.site_of(link), name)


class Updates(Base):
    def test_install_then_update_then_reload(self):
        self.patch("fetch", PyPI("1.0"))
        self.assertTrue(p.refresh())
        self.assertEqual(p.load_ytdlp().V, "1.0")
        self.patch("fetch", PyPI("2.0"))
        self.assertTrue(p.refresh(force=True))
        self.assertEqual(p.load_ytdlp().V, "2.0")
        self.assertEqual(sorted(x.name for x in p.LIB.iterdir()), ["certifi-2.0", "yt-dlp-2.0"])
        self.assertFalse(p.refresh(force=True))

    def test_damaged_engine_repairs_itself(self):
        self.patch("fetch", PyPI())
        p.refresh()
        broken = p.installed("yt-dlp") / "yt_dlp/__init__.py"
        for damage in (lambda: broken.write_text("ceci n'est pas ( du Python"), broken.unlink):
            damage()
            self.assertEqual(p.load_ytdlp().V, "1.0")

    def test_install_command_replaces_files(self):
        self.patch("fetch", PyPI())
        self.patch("ffmpeg_works", lambda: False)
        engine = SimpleNamespace(version=SimpleNamespace(__version__="1.0"))
        self.patch("load_ytdlp", lambda repair=True: engine)
        p.main(["install"])
        extra = p.installed("yt-dlp") / "reste"
        extra.touch()
        self.assertEqual(p.main(["install"]), 0)
        self.assertFalse(extra.exists())
        self.assertIn("Moteur prêt", self.out.getvalue())

    def test_replaces_itself_only_with_a_complete_file(self):
        me = p.HOME / "pellicule.py"
        me.parent.mkdir(parents=True)
        current = (ROOT / "docs/pellicule.py").read_bytes()
        me.write_bytes(current)
        self.patch("__file__", str(me))
        p.save_state({"source": "https://exemple.github.io/pellicule/pellicule.py"})
        cuts = [current[:n] for n in (0, 900, len(current) // 2, len(current) - 30)]
        for data in (*cuts, b"<html>404</html>", p.Problem("hors ligne")):
            self.patch("fetch", mock.Mock(side_effect=[data] if isinstance(data, bytes) else data))
            with self.assertRaises(Exception):
                p.update_self()
            self.assertEqual(me.read_bytes(), current)
        newer = current.replace(b'VERSION = "', b'VERSION = "9.')
        self.patch("fetch", lambda url, timeout=0: newer if "exemple" in url else PyPI()(url))
        p.refresh()
        self.assertEqual(me.read_bytes(), newer)
        self.assertTrue(p.load_state()["relancer"])
        self.assertFalse(p.update_self())

    def test_new_file_takes_the_place_of_the_old_one(self):
        self.patch("fetch", PyPI())
        self.patch("ffmpeg_works", lambda: True)
        self.patch("load_ytdlp", lambda repair=True: SimpleNamespace(version=SimpleNamespace(__version__="1.0")))
        p.HOME.mkdir(parents=True)
        fresh = p.HOME / "pellicule-neuf.py"
        self.patch("__file__", str(fresh))
        for cut in (True, False):
            fresh.write_text("neuf" if cut else "neuf\n# fin de pellicule.py\n")
            (p.HOME / "pellicule.py").write_text("ancien")
            if cut:
                with self.assertRaisesRegex(p.Problem, "coupé"):
                    p.main(["install"])
                self.assertEqual((p.HOME / "pellicule.py").read_text(), "ancien")
                fresh.unlink()
        self.assertEqual(p.main(["install"]), 0)
        self.assertTrue((p.HOME / "pellicule.py").read_text().startswith("neuf"))
        self.assertFalse(fresh.exists())

    def test_a_cut_file_does_nothing(self):
        """Quel que soit l'endroit de la coupure, l'ancien moteur reste en place."""
        import subprocess
        whole = (ROOT / "docs/pellicule.py").read_bytes()
        p.HOME.mkdir(parents=True)
        old, fresh = p.HOME / "pellicule.py", p.HOME / "pellicule-neuf.py"
        old.write_text("ancien")
        start = whole.index(b'if __name__ == "__main__":')
        for size in (0, 700, len(whole) // 2, start, start + 30, len(whole) - 30):
            fresh.write_bytes(whole[:size])
            subprocess.run([sys.executable, str(fresh), "install"], capture_output=True, timeout=20,
                           env={**os.environ, "PELLICULE_HOME": str(p.HOME / "x"), "HTTPS_PROXY": "http://localhost:9"})
            self.assertEqual(old.read_text(), "ancien", size)

    def test_silent_network_is_reported_quickly(self):
        import socket
        with socket.create_server(("localhost", 0)) as mute:  # accepte, ne répond jamais
            real = p.fetch
            self.patch("fetch", lambda url, timeout: real(f"http://localhost:{mute.getsockname()[1]}/", 0.3))
            with mock.patch.dict(os.environ, {"no_proxy": "localhost"}), \
                    self.assertRaisesRegex(p.Problem, "Pas de connexion"):
                p.check_network(VIDEO)
        error = p.Problem("refusé")
        error.__cause__ = p.urllib.error.HTTPError("", 429, "", {}, None)
        self.patch("fetch", mock.Mock(side_effect=error))
        p.check_network(VIDEO)  # YouTube répond : le réseau marche
        self.patch("fetch", mock.Mock(side_effect=[p.Problem("microcoupure"), b""]))
        p.check_network("https://exemple.fr/a/b?c")
        for call in p.fetch.call_args_list:  # un site qui filtre les inconnus passerait pour muet
            self.assertNotIn("exemple.fr", call.args[0])

    def test_ignores_an_unsafe_source(self):
        fetch = self.patch("fetch", mock.Mock())
        for source in ("", "http://exemple.com/x.py", "file:///etc/passwd"):
            p.save_state({"source": source})
            self.assertFalse(p.update_self())
        fetch.assert_not_called()

    def test_no_check_when_recent_check_when_old(self):
        pypi = self.patch("fetch", PyPI())
        p.refresh()
        before = pypi.calls
        p.refresh()
        self.assertEqual(pypi.calls, before)
        p.save_state({**p.load_state(), "verifie": time.time() - p.UPDATE_EVERY - 1})
        p.refresh()
        self.assertGreater(pypi.calls, before)

    def test_offline_keeps_working_engine(self):
        self.patch("fetch", PyPI())
        p.refresh()
        self.patch("fetch", mock.Mock(side_effect=p.Problem("hors ligne")))
        self.assertFalse(p.refresh(force=True))
        self.assertEqual(p.load_ytdlp().V, "1.0")

    def test_offline_first_install_explains(self):
        self.patch("fetch", mock.Mock(side_effect=p.Problem("hors ligne")))
        with self.assertRaisesRegex(p.Problem, "hors ligne"):
            p.refresh()

    def test_damaged_file_is_refused(self):
        self.patch("fetch", PyPI(damaged=True))
        with self.assertRaisesRegex(p.Problem, "abîmé"):
            p.refresh()
        self.assertIsNone(p.installed("certifi"))

    def test_the_screen_updates_only_an_older_engine(self):
        self.patch("load_ytdlp", lambda: SimpleNamespace(version=SimpleNamespace(__version__="1.0")))
        fetch = self.patch("fetch", PyPI())
        self.assertEqual(p.main(["update", str(p.LEVEL)]), 0)
        self.assertEqual((fetch.calls, self.out.getvalue()), (0, ""))
        p.main(["update", str(p.LEVEL + 1)])
        self.assertGreater(fetch.calls, 0)

    def test_python_too_old(self):
        self.patch("fetch", PyPI(python=">=3.99"))
        with self.assertRaisesRegex(p.Problem, "a-Shell est trop ancienne"):
            p.refresh()

    def test_corrupt_state_is_repaired(self):
        self.patch("fetch", PyPI())
        p.HOME.mkdir(parents=True)
        p.STATE.write_text("{cassé")
        self.assertTrue(p.refresh())


class Download(Base):
    def setUp(self):
        super().setUp()
        self.patch("refresh", mock.Mock(return_value=False))
        self.patch("load_ytdlp", mock.Mock())
        self.patch("check_network", mock.Mock())

    def fake_fetch(self, *outcomes):
        """Chaque appel donne une vidéo (titre), une erreur, ou plusieurs résultats (liste) pour un même lien."""
        def run(_engine, job, _clients):
            outcome = outcomes[min(run.calls, len(outcomes) - 1)]
            run.calls += 1
            several = outcome if isinstance(outcome, list) else [outcome]
            job.found = len(several)
            for number, item in enumerate(several):
                key = f"{job.link[-3:]}{number}"
                if key in job.done:
                    continue
                if isinstance(item, Exception):
                    raise item
                job.folder.mkdir(parents=True, exist_ok=True)
                path = job.folder / f"{key}.mp4"
                path.write_bytes(mp4(b"ftyp", b"moov", b"mdat"))
                yield key, path, {"title": item, "uploader": "Auteur - Topic"}
        run.calls = 0
        return self.patch("fetch_videos", run)

    def on_iphone(self, save):
        self.patch("on_ios", lambda: True)
        self.shell = self.patch("shell", mock.Mock())
        self.patch("Photos", lambda: mock.Mock(save=save))

    def test_saves_and_opens_photos(self):
        self.fake_fetch("Mon/film : 1")
        save = mock.Mock()
        self.on_iphone(save)
        self.assertEqual(p.main(["get", "-q", "720", f"ids:{VIDEO}"]), 0)
        self.assertEqual(save.call_args.args[1], "Mon film 1.mp4")
        self.shell.assert_called_with("openurl photos-redirect://")
        self.assertEqual(list(p.TMP.iterdir()), [])

    def test_rescue_updates_then_succeeds(self):
        run = self.fake_fetch(Exception("HTTP Error 403: Forbidden"), "Film")
        self.on_iphone(mock.Mock())
        self.assertEqual(p.main(["get", f"ids:{VIDEO}"]), 0)
        self.assertEqual(run.calls, 2)
        p.refresh.assert_called_with(force=True)

    def test_advises_to_retry_after_an_update(self):
        self.fake_fetch(p.Problem("raté"))
        self.on_iphone(mock.Mock())
        p.refresh.side_effect = lambda **_: p.save_state({**p.load_state(), "relancer": True})
        p.main(["get", f"ids:{VIDEO}"])
        self.assertIn("relance les vidéos à revoir", self.out.getvalue())
        p.refresh.side_effect = None
        self.out.truncate(0)
        p.main(["get", f"ids:{VIDEO}"])
        self.assertNotIn("relance les vidéos à revoir", self.out.getvalue())

    def test_first_save_warns_about_the_wait(self):
        self.fake_fetch("Film")
        self.on_iphone(mock.Mock())
        p.main(["get", "ids:abcdefghijk,ABCDEFGHIJK"])
        self.assertEqual(self.out.getvalue().count("quelques minutes"), 1)

    def test_private_video_is_not_retried(self):
        run = self.fake_fetch(Exception("ERROR: [youtube] x: Private video. Sign in"))
        self.on_iphone(mock.Mock())
        self.assertEqual(p.main(["get", f"ids:{VIDEO}"]), 1)
        self.assertEqual(run.calls, 1)
        self.assertIn("Vidéo privée", self.out.getvalue())

    def test_one_failure_does_not_stop_the_others(self):
        self.fake_fetch(p.Problem("C'est un direct"), "Film")
        save = mock.Mock()
        self.on_iphone(save)
        self.assertEqual(p.main(["get", "ids:abcdefghijk,ABCDEFGHIJK"]), 1)
        self.assertEqual(save.call_count, 1)
        self.assertIn("1 enregistrée(s), 1 à revoir", self.out.getvalue())

    def test_refused_by_photos_keeps_the_file(self):
        self.fake_fetch("Film")
        self.on_iphone(mock.Mock(side_effect=p.Problem(p.Photos.DENIED)))
        self.assertEqual(p.main(["get", f"ids:{VIDEO}"]), 1)
        self.assertTrue((p.KEPT / "Film.mp4").is_file())
        self.assertIn("app Fichiers", self.out.getvalue())

    def test_same_title_is_not_overwritten(self):
        self.fake_fetch("Film")
        self.on_iphone(mock.Mock(side_effect=OSError(28, "No space left on device")))
        p.main(["get", "ids:abcdefghijk,ABCDEFGHIJK"])
        self.assertEqual(sorted(x.name for x in p.KEPT.iterdir()), ["Film 2.mp4", "Film.mp4"])
        self.assertIn("Plus assez de place", self.out.getvalue())

    def test_unexpected_error_does_not_stop_the_others(self):
        self.fake_fetch("Film")
        self.patch("store", mock.Mock(side_effect=[OSError(28, "No space left on device"), True]))
        self.assertEqual(p.main(["get", "ids:abcdefghijk,ABCDEFGHIJK"]), 1)
        self.assertIn("1 enregistrée(s), 1 à revoir", self.out.getvalue())

    def test_playlist_and_nonsense(self):
        for text, expected in (("https://youtube.com/playlist?list=PL1", "playlist"), ("salut", "Aucun lien")):
            with self.assertRaisesRegex(p.Problem, expected):
                p.main(["get", text])
        with self.assertRaisesRegex(p.Problem, "Qualité inconnue"):
            p.main(["get", "-q", "9000", f"ids:{VIDEO}"])
        with self.assertRaisesRegex(p.Problem, "Format inconnu"):
            p.main(["get", "-f", "avi", f"ids:{VIDEO}"])

    def test_several_videos_in_one_link(self):
        """Un nouvel essai ne reprend que ce qui manque."""
        self.patch("fit_for_photos", lambda path: path)
        run = self.fake_fetch(["Un", Exception("HTTP Error 429"), "Trois"], ["Un", "Deux", "Trois"])
        save = mock.Mock()
        self.on_iphone(save)
        self.assertEqual(p.main(["get", "https://www.instagram.com/p/abc"]), 0)
        self.assertEqual([call.args[1] for call in save.call_args_list], ["Un.mp4", "Deux.mp4", "Trois.mp4"])
        self.assertIn("Terminé : 3 vidéos", self.out.getvalue())
        run = self.fake_fetch(["Un", Exception("HTTP Error 429")])
        self.assertEqual(p.main(["get", "https://www.instagram.com/p/def"]), 1)
        self.assertEqual(run.calls, 2)  # pas les quatre essais prévus pour YouTube
        self.assertIn("Instagram limite ta connexion", self.out.getvalue())
        self.assertIn("1 enregistrée(s), 1 à revoir", self.out.getvalue())

    def test_a_failed_conversion_is_explained(self):
        self.patch("fit_for_photos", mock.Mock(side_effect=OSError(28, "No space left on device")))
        run = self.fake_fetch("Film")
        self.on_iphone(mock.Mock())
        self.assertEqual(p.main(["get", "https://exemple.fr/abc"]), 1)
        self.assertEqual(run.calls, 1)
        self.assertIn("Plus assez de place", self.out.getvalue())

    def test_mp3_goes_to_files(self):
        self.fake_fetch("Ma/chanson")
        self.on_iphone(mock.Mock())
        made = self.patch("make_mp3", mock.Mock(side_effect=lambda path, title, artist: path.rename(path.with_suffix(".mp3"))))
        self.assertEqual(p.main(["get", "-f", "mp3", f"ids:{VIDEO}"]), 0)
        self.assertEqual(made.call_args.args[1:], ("Ma/chanson", "Auteur"))
        self.assertTrue((p.MUSIC / "Ma chanson.mp3").is_file())
        self.assertRegex(self.shell.call_args.args[0], r"^openurl shareddocuments:///\S+/Pellicule/MP3$")
        self.assertIn("› MP3 › Ma chanson.mp3", self.out.getvalue())

    def test_sound_is_kept_even_without_mp3(self):
        self.fake_fetch("Chanson")
        self.on_iphone(mock.Mock())
        self.patch("make_mp3", mock.Mock(side_effect=RuntimeError("jsc : absent")))
        self.patch("ffmpeg", lambda *args: args[-1].write_bytes(b"son"))
        self.assertEqual(p.main(["get", "-f", "mp3", f"ids:{VIDEO}"]), 0)
        self.assertTrue((p.MUSIC / "Chanson.m4a").is_file())
        self.assertIn("Je garde le son en M4A", self.out.getvalue())

    def test_old_leftovers_are_removed(self):
        for name, age in (("vieux", p.STALE_AFTER + 9), ("recent", 0)):
            (p.TMP / name).mkdir(parents=True)
            os.utime(p.TMP / name, (time.time() - age,) * 2)
        p.clean_leftovers()
        self.assertEqual([x.name for x in p.TMP.iterdir()], ["recent"])


class Conversion(Base):
    def video(self, name="v.mp4"):
        p.HOME.mkdir(parents=True, exist_ok=True)
        path = p.HOME / name
        path.write_bytes(mp4(b"ftyp", b"moov", b"mdat"))
        return path

    def test_converts_only_what_photos_refuses(self):
        h264, aac = "h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709), 1280x720", "aac (LC) (mp4a / 0x6134706D), 44100 Hz"
        for name, video, audio, expected in (
                ("v.mp4", h264, aac, None),
                ("v.mp4", h264, "", None),
                ("v.mp4", "hevc (Main) (hvc1 / 0x31637668), yuv420p(tv), 1080x1920", aac, None),
                ("v.mp4", "hevc (Main) (hev1 / 0x31766568), yuv420p(tv), 1080x1920", aac, "-c:v copy -tag:v hvc1 -map 0:a:0 -c:a copy"),
                ("v.ts", h264, aac, "-c:v copy -map 0:a:0 -c:a copy"),
                ("v.mp4", h264, "mp3 (mp4a / 0x6134706D)", "-c:v copy -map 0:a:0 -c:a aac -b:a 160k"),
                ("v.mp4", h264.replace("yuv420p", "yuv444p"), aac, "-b:v 5M -map 0:a:0 -c:a copy"),
                ("v.webm", "vp9 (Profile 0), yuv420p(tv), 1920x1080", "opus, 48000 Hz", "-b:v 8M -map 0:a:0 -c:a aac -b:a 160k"),
                ("v.webm", "vp8, yuv420p, 270x480", "vorbis", "-b:v 2500k -map 0:a:0 -c:a aac -b:a 160k")):
            commands = []
            self.patch("describe", lambda path: [video, audio])
            self.patch("ffmpeg", lambda *args: (commands.append(" ".join(map(str, args))), args[-1].write_bytes(mp4(b"ftyp", b"moov", b"mdat"))))
            source = self.video(name)
            result = p.fit_for_photos(source)
            self.assertTrue(result.is_file())
            if expected is None:
                self.assertEqual((result, commands), (source, []), video)
            else:
                self.assertIn(expected, commands[0])
                self.assertNotRegex(commands[0], r"[?*]")  # jokers du terminal d'a-Shell
                self.assertFalse(source.exists())  # la place n'est pas prise deux fois

    def test_failed_conversion(self):
        self.patch("ffmpeg", lambda *args: "")
        for description, words in ((["vp9, 640x360", ""], "conversion"), (["", "aac"], "que du son"), (["", ""], "illisible")):
            self.patch("describe", lambda path: description)
            with self.assertRaisesRegex(p.Problem, words):
                p.fit_for_photos(self.video())

    def test_mp3_encoder_is_checked_then_kept(self):
        real = (ROOT / "docs/mp3.js").read_bytes()
        with self.assertRaisesRegex(p.Problem, "Réinstalle"):
            p.mp3_encoder()
        p.save_state({"source": "https://exemple.github.io/pellicule/pellicule.py"})
        self.patch("fetch", mock.Mock(return_value=real[:-9]))
        self.patch("refresh", lambda force: None)
        with self.assertRaisesRegex(p.Problem, "pas le bon"):
            p.mp3_encoder()
        self.patch("refresh", lambda force: p.save_state({**p.load_state(), "relancer": True}))
        with self.assertRaisesRegex(p.Problem, "a changé"):  # l'encodeur en ligne va avec un moteur plus récent
            p.mp3_encoder()
        fetch = self.patch("fetch", mock.Mock(return_value=real))
        for _ in range(2):
            self.assertEqual(p.mp3_encoder(), real.decode())
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.args, ("https://exemple.github.io/pellicule/mp3.js",))

    def test_label(self):
        tag = p.id3("Été", "")
        size = tag[6] << 21 | tag[7] << 14 | tag[8] << 7 | tag[9]
        self.assertEqual((tag[:3], len(tag)), (b"ID3", 10 + size))
        self.assertIn("Été".encode("utf-16"), tag)
        self.assertNotIn(b"TPE1", tag)


class Details(Base):
    def test_a_title_cannot_drive_the_terminal(self):
        trap = "Vidéo\033]52;c;cGllZ2U=\007 \033[2J\x9b2J\u202e👨‍👩‍👧\nfin"
        p.say(trap)
        p.live(trap)
        shown = self.out.getvalue().replace("\r\033[K", "")
        self.assertNotRegex(shown, r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u202e]")
        self.assertIn("👨‍👩‍👧", shown)
        self.assertEqual(shown.count("\n"), 1)
        self.assertNotRegex(p.file_name(trap), r"[\x00-\x1f\x7f-\x9f]")

    def test_mp4_check(self):
        path = Path(tempfile.mkdtemp()) / "x.mp4"
        for data, expected in ((mp4(b"ftyp", b"moov", b"mdat"), True), (mp4(b"ftyp", b"mdat"), False),
                               (mp4(b"ftyp", b"moov", b"mdat")[:-2], False), (b"", False)):
            path.write_bytes(data)
            self.assertEqual(p.is_mp4(path), expected)

    def test_progress_covers_picture_and_sound(self):
        ratios = []
        bar = p.Progress(1000)
        bar.draw = lambda ratio, speed=None: ratios.append(ratio)
        for status, size in (("downloading", 450), ("finished", 900), ("downloading", 50)):
            bar.shown = 0
            bar({"status": status, "downloaded_bytes": size, "total_bytes": size})
        self.assertEqual(ratios, [0.45, 0.95])

    def test_lines_fit_a_small_iphone(self):
        import re
        with mock.patch.object(p, "width", lambda: 38):
            p.Progress.draw(1.0, 123.4e6)
        line = re.sub(r"\033\[[0-9;]*[mK]|\r", "", self.out.getvalue())
        self.assertLess(len(line), 38)

    def test_every_explanation_is_reachable(self):
        for error, words in (("Sign in to confirm you’re not a bot", "4G/5G"),
                             ("Sign in to confirm your age", "limite d'âge"),
                             ("Join this channel to get access to members-only content", "membres"),
                             ("[Errno 28] No space left on device", "place"),
                             ("The read operation timed out", "connexion"),
                             ("Requested format is not available", "YouTube a changé"),
                             ("The uploader has not made this video available in your country", "pays"),
                             ("HTTP Error 403: Forbidden", "YouTube a changé"),
                             ("Unable to connect to proxy: 403 Forbidden", "connexion"),
                             ("ERROR: [youtube] aqz-KE-bpKQ: Unable to download API page: [Errno 8] "
                              "nodename nor servname provided, or not known", "Pas de connexion"),
                             ("[Errno 51] Network is unreachable", "Pas de connexion"),
                             ("ERROR: [youtube] a-429-cdefg: Private video", "privée"),
                             ("Video unavailable", "introuvable"),
                             ("This content isn't available, try again later", "une heure"),
                             ("ERROR: current version is broken", "inattendue"),
                             ("Video unavailable. This video has been removed", "supprimée")):
            self.assertIn(words, p.explain(error)[0], error)
        for error, words in (("ERROR: Unsupported URL: https://exemple.fr/login/drm", "Aucune vidéo"),
                             ("ERROR: [twitter] 1: No video could be found in this tweet", "Aucune vidéo"),
                             ("ERROR: [twitter] 1: NSFW tweet requires authentication. Use --cookies", "demande un compte"),
                             ("ERROR: [Instagram] a: Unable to download webpage: HTTP Error 429: Too Many Requests", "4G/5G"),
                             ("ERROR: [Instagram] a: Requested content is not available, rate-limit reached or login required", "compte"),
                             ("ERROR: [TikTok] 1: Unable to solve JS challenge", "a changé"),
                             ("ERROR: [generic] x: Unable to download webpage: HTTP Error 404: Not Found", "introuvable"),
                             ("ERROR: [generic] x: HTTP Error 403: Forbidden", "refuse"),
                             ("ERROR: [generic] connection: This video is DRM protected", "protégée contre la copie"),
                             ("<urlopen error [Errno 8] nodename nor servname provided>", "ne répond pas")):
            message = p.explain(error, "Instagram")[0]
            self.assertIn(words, message, error)
            self.assertNotIn("YouTube", message)


if __name__ == "__main__":
    unittest.main()
