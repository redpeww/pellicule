"""Regarde de l'extérieur ce que l'iPhone simulé a vraiment rangé dans Photos.

Usage : phototheque.py DOSSIER_DATA_DU_SIMULATEUR NOM:VIDEO_ATTENDUE...
"""
import hashlib
import sqlite3
import sys
import time
from pathlib import Path


def videos(media):
    """Liste (nom d'origine, durée, fichier) des vidéos de la photothèque."""
    base = sqlite3.connect(f"file:{media}/PhotoData/Photos.sqlite?mode=ro", uri=True, timeout=10)
    try:
        rows = base.execute(
            "SELECT b.ZORIGINALFILENAME, a.ZDURATION, a.ZDIRECTORY, a.ZFILENAME FROM ZASSET a "
            "JOIN ZADDITIONALASSETATTRIBUTES b ON b.ZASSET = a.Z_PK "
            "WHERE a.ZKIND = 1 AND a.ZTRASHEDSTATE = 0").fetchall()
    finally:
        base.close()
    return [(name, round(duration, 1), media / folder / file) for name, duration, folder, file in rows]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(data, *pairs):
    media, found = Path(data) / "Media", []
    names, files = zip(*(pair.split(":", 1) for pair in pairs))
    expected = dict(zip(names, files))
    limit = time.time() + 20
    while len(found) < len(names) and time.time() < limit:
        found = videos(media)
        time.sleep(1)
    print("Vidéos dans la photothèque :", [(n, d, str(f.relative_to(media))) for n, d, f in found])
    # Ni vidéo manquante, ni la vidéo abîmée.
    assert sorted(v[:2] for v in found) == sorted((name, 3.0) for name in names)
    for name, _, file in found:
        assert digest(file) == digest(Path(expected[name])), f"{name} : la vidéo a été modifiée"
    print("PHOTOTHEQUE_OK")


if __name__ == "__main__":
    main(*sys.argv[1:])
