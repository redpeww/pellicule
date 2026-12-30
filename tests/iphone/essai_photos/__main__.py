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
if "--installe" in sys.argv:  # simctl ne donne un droit qu'à une app déjà installée
    sys.exit(0)
if "--alerte" in sys.argv:
    # Laisse le temps à run.sh de photographier la demande d'autorisation.
    print("Accès Photos avant la demande :", photos.status())
    photos.request()
    time.sleep(20)
    sys.exit(0)


def main():
    assert p.on_ios(), sys.platform
    # iOS rappelle ce bloc plus tard, sur un autre fil : il ne doit rien casser.
    photos.request()
    time.sleep(1)
    assert photos.status() == 3, photos.status()
    # Droit de lecture (niveau 2) : l'app n'en a pas besoin, run.sh vérifie de l'extérieur.
    print("Accès : ajout", photos.status(), "| lecture", photos.send(
        photos.cls("PHPhotoLibrary"), "authorizationStatusForAccessLevel:", 2,
        returns=ctypes.c_long, types=[ctypes.c_long]))
    work = Path(tempfile.mkdtemp())
    adapted = [(file, file.stem) for file in sorted((HERE / "adaptees").glob("*.mp4"))]
    assert len(adapted) == 3, adapted
    for source, title in [(HERE / "essai.mp4", "Été / l'essai : 1"), (HERE / "essai.mp4", "Deuxième"), *adapted]:
        video = work / "abc.mp4"
        shutil.copy(source, video)
        assert p.is_mp4(video)
        start = time.time()
        assert p.store(video, title), "Photos a refusé la vidéo"
        waits.append(time.time() - start)
        print(f"{title} : enregistrée en {waits[-1]:.1f} s")
        assert not video.exists(), "la vidéo doit être déplacée, pas copiée"
    # Le tout premier peut être long (de 11 à 197 s mesurées, cause inconnue), pas les suivants.
    assert max(waits[1:]) < 10, waits

    broken = work / "casse.mp4"
    broken.write_bytes(b"pas une video" * 100)
    assert not p.store(broken, "Cassée"), "un fichier abîmé doit être refusé sans planter"
    assert (p.KEPT / "Cassée.mp4").is_file()
    print("PHOTOS_OK")


# a-Shell lance Python hors du fil principal : on fait pareil.
errors, waits = [], []


def guarded():
    try:
        main()
    except BaseException as error:
        errors.append(error)


thread = threading.Thread(target=guarded)
thread.start()
thread.join(600)
if thread.is_alive():
    raise TimeoutError("Photos ne répond pas")
if errors:
    raise errors[0]
