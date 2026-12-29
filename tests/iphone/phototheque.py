"""Regarde de l'extérieur ce que l'iPhone simulé a vraiment rangé dans Photos.

Usage : phototheque.py DOSSIER_DATA_DU_SIMULATEUR VIDEO_ATTENDUE NOM_ATTENDU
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


def main(data, expected, name):
    media, found = Path(data) / "Media", []
    limit = time.time() + 20
    while not found and time.time() < limit:
        found = videos(media)
        time.sleep(1)
    print("Vidéos dans la photothèque :", [(n, d, str(f.relative_to(media))) for n, d, f in found])
    assert len(found) == 1, "il faut exactement une vidéo : la bonne, pas l'abîmée"
    assert found[0][:2] == (name, 3.0), found[0][:2]
    assert digest(found[0][2]) == digest(Path(expected)), "la vidéo a été modifiée"
    print("PHOTOTHEQUE_OK")


if __name__ == "__main__":
    main(*sys.argv[1:])
