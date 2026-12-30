# Pellicule

Colle un lien YouTube sur ton iPhone, la vidéo arrive dans Photos. Sans ordinateur, sans serveur, sans abonnement.

## Installation

1. Sur l'iPhone, ouvre **<https://redpeww.github.io/pellicule/>** dans **Safari**, touche **•••** puis **Partager** (ou directement **Partager**), puis **Sur l'écran d'accueil**.
2. Ouvre Pellicule depuis sa nouvelle icône et suis les deux étapes restantes : installer l'app gratuite **a-Shell mini**, puis toucher **Installer le moteur**.

Ensuite : copie un lien dans YouTube, touche **Coller**, puis **Télécharger dans Photos**.

## Comment ça marche

| Fichier | Rôle |
| --- | --- |
| `docs/index.html`, `app.js`, `style.css` | L'interface. Elle ne contacte aucun serveur, sauf YouTube pour les titres et les miniatures. |
| `docs/pellicule.py` | Le moteur, exécuté par a-Shell sur l'iPhone. |

iOS interdit à une page web de télécharger depuis YouTube et d'écrire dans Photos. Le bouton ouvre donc un lien `ashell:` qui lance le moteur dans a-Shell. Le moteur récupère l'image (H.264) et le son (AAC) avec [yt-dlp](https://github.com/yt-dlp/yt-dlp), les assemble sans perte avec ffmpeg, puis les range dans Photos.

yt-dlp vient de PyPI. L'empreinte SHA-256 publiée par PyPI est vérifiée pour écarter un fichier abîmé. Il se met à jour tous les trois jours et après un échec. `pellicule.py` se remplace lui-même au même rythme par la version du site, après avoir vérifié qu'elle est complète.

## État

- L'interface, le téléchargement et l'assemblage sont testés.
- L'enregistrement dans Photos est testé sur un iPhone simulé (iOS 26.5) : la vidéo arrive dans la photothèque, identique à l'original, avec le seul droit d'ajouter. Une vidéo abîmée est refusée et gardée dans Fichiers.
- Reste à faire : l'essai complet sur un vrai iPhone, avec a-Shell mini installé depuis l'App Store.

## Limites

- 1080p au maximum : au-delà, YouTube n'offre que des formats que Photos refuse.
- Pas de vidéos privées, payantes, avec limite d'âge, ni de directs en cours.
- Il faut rester dans a-Shell pendant le téléchargement. S'il est interrompu, relancer le même lien le reprend.

Ne télécharge que ce que tu as le droit de garder : tes vidéos, celles sous licence libre, ou avec l'accord de leur auteur.

## Publication

Chaque envoi sur `main` lance les tests, puis `publier.sh` copie `docs/` sur la branche `gh-pages`, que GitHub Pages met en ligne. L'app installée garde une version entière en mémoire et prend la nouvelle dès qu'elle est complète.

## Tests

```sh
python3 -m unittest discover tests   # moteur, hors ligne
node tests/test_app.js               # interface sur iPhone émulé (Playwright)
python3 tests/parcours.py            # vrai téléchargement, du bouton au fichier
tests/iphone/run.sh                  # enregistrement dans Photos, iPhone simulé (Mac)
```
