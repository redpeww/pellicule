"""S'exécute dans le simulateur iPhone, avec le vrai framework Photos d'iOS."""
import ctypes
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ["PELLICULE_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(HERE))
import pellicule as p  # noqa: E402

photos = p.Photos()
if "--installe" in sys.argv:
    print("App de test installée, accès Photos :", photos.status())
    sys.exit(0)


def videos():
    """Liste (nom, durée) des vidéos de la photothèque."""
    c = ctypes
    assets = photos.send(photos.cls("PHAsset"), "fetchAssetsWithMediaType:options:", 2, None,
                         types=[c.c_long, c.c_void_p])
    found = []
    for i in range(photos.send(assets, "count", returns=c.c_ulong)):
        asset = photos.send(assets, "objectAtIndex:", i, types=[c.c_ulong])
        resources = photos.send(photos.cls("PHAssetResource"), "assetResourcesForAsset:", asset,
                                types=[c.c_void_p])
        name = photos.send(photos.send(resources, "firstObject"), "originalFilename")
        found.append((photos.send(name, "UTF8String", returns=c.c_char_p).decode(),
                      round(photos.send(asset, "duration", returns=c.c_double), 1)))
    return found


def main():
    assert p.on_ios(), sys.platform
    # iOS rappelle ce bloc plus tard, sur un autre fil : il ne doit rien casser.
    photos.request()
    time.sleep(1)
    assert photos.status() == 3, photos.status()
    before = videos()
    work = Path(tempfile.mkdtemp())
    video = work / "abc.mp4"
    shutil.copy(HERE / "essai.mp4", video)
    assert p.is_mp4(video)
    assert p.store(video, "Été / l'essai : 1"), "Photos a refusé la vidéo"
    assert not video.exists(), "la vidéo doit être déplacée, pas copiée"
    after = videos()
    print("Avant :", before, "| après :", after)
    assert len(after) == len(before) + 1
    assert ("Été l'essai 1.mp4", 3.0) in after

    broken = work / "casse.mp4"
    broken.write_bytes(b"pas une video" * 100)
    assert not p.store(broken, "Cassée"), "un fichier abîmé doit être refusé sans planter"
    assert (p.KEPT / "Cassée.mp4").is_file()
    assert len(videos()) == len(after)
    print("PHOTOS_OK")


# a-Shell lance Python hors du fil principal : on fait pareil.
errors = []


def guarded():
    try:
        main()
    except BaseException as error:
        errors.append(error)


thread = threading.Thread(target=guarded)
thread.start()
thread.join(120)
if thread.is_alive():
    raise TimeoutError("Photos ne répond pas")
if errors:
    raise errors[0]
