# Pellicule

Colle un lien sur ton iPhone (YouTube, X, TikTok, Instagram ou une page web) : la vidéo arrive dans Photos, ou son MP3 dans Fichiers. Sans ordinateur, sans serveur, sans abonnement.

## Installation

1. Sur l'iPhone, ouvre **<https://redpeww.github.io/pellicule/>** dans **Safari**, touche **•••** puis **Partager** (ou directement **Partager**), puis **Sur l'écran d'accueil**.
2. Ouvre Pellicule depuis sa nouvelle icône et suis les deux étapes restantes : installer l'app gratuite **a-Shell mini**, puis toucher **Installer le moteur**.

Ensuite : copie le lien d'une vidéo, touche **Coller**, choisis **Vidéo MP4** ou **Son MP3**, puis **Télécharger**.

## Comment ça marche

| Fichier | Rôle |
| --- | --- |
| `docs/index.html`, `app.js`, `style.css` | L'interface. Elle ne contacte aucun serveur, sauf YouTube pour les titres et les miniatures. |
| `docs/pellicule.py` | Le moteur, exécuté par a-Shell sur l'iPhone. |
| `docs/mp3.js` | L'encodeur MP3, téléchargé par le moteur au premier MP3. |

iOS interdit à une page web de télécharger depuis un autre site et d'écrire dans Photos. Le bouton ouvre donc un lien `ashell:` qui lance le moteur dans a-Shell. Le moteur récupère l'image (H.264) et le son (AAC) avec [yt-dlp](https://github.com/yt-dlp/yt-dlp), les assemble sans perte avec ffmpeg, puis les range dans Photos.

- **Autres sites.** yt-dlp connaît X, TikTok, Instagram et beaucoup d'autres. Pour une page qu'il ne connaît pas, le moteur cherche un fichier vidéo dans son code ou dans un lecteur intégré. Si Photos refuse le format, la vidéo est convertie sur l'iPhone.
- **MP3.** Le ffmpeg d'a-Shell n'a pas d'encodeur MP3. Le moteur utilise [LAME](https://lame.sourceforge.io) compilé en WebAssembly (paquet [wasm-media-encoders](https://github.com/arseneyr/wasm-media-encoders)), avec la commande `jsc` d'a-Shell. Si elle échoue, le son est gardé en M4A.
- **Aucun compte.** Le moteur ne voit que ce qui est public.

yt-dlp vient de PyPI. L'empreinte SHA-256 publiée par PyPI est vérifiée pour écarter un fichier abîmé. Il se met à jour tous les trois jours et après un échec. `pellicule.py` se remplace lui-même au même rythme par la version du site, après avoir vérifié qu'elle est complète.

## État

- Les vidéos YouTube fonctionnent sur un vrai iPhone, avec a-Shell mini.
- Téléchargements réels réussis sur un ordinateur : X, TikTok, Instagram et une page web en MP4 ; X, TikTok et une page web en MP3.
- L'encodeur MP3 est testé dans WebKit, le moteur JavaScript d'a-Shell, sur Mac. Il reste à l'essayer sur un vrai iPhone.
- L'enregistrement dans Photos est testé sur un iPhone simulé (iOS 26.5) : la vidéo arrive dans la photothèque, identique à l'original, avec le seul droit d'ajouter. Une vidéo abîmée est refusée et gardée dans Fichiers.

## Limites

- 1080p au maximum.
- Rien de privé, de payant ou de soumis à une limite d'âge, ni de directs en cours. Instagram et X exigent parfois un compte, même pour une vidéo publique.
- Pas de services protégés contre la copie (Netflix, Disney+…). Certains sites refusent les téléchargements automatiques. Les hébergeurs de copies pirates ne sont pas pris en charge.
- 10 vidéos au maximum par lien.
- Il faut rester dans a-Shell pendant le téléchargement. S'il est interrompu, relancer le même lien le reprend.

Ne télécharge que ce que tu as le droit de garder : tes vidéos, celles sous licence libre, ou avec l'accord de leur auteur.

## Publication

Chaque envoi sur `main` lance les tests, puis `publier.sh` copie `docs/` sur la branche `gh-pages`, que GitHub Pages met en ligne. L'app installée garde une version entière en mémoire et prend la nouvelle dès qu'elle est complète.

## Tests

```sh
python3 -m unittest discover tests   # moteur, hors ligne
node tests/test_app.js               # interface sur iPhone émulé (Playwright)
python3 tests/parcours_sites.py      # fausses pages web, vraies conversions et vrai MP3
python3 tests/parcours.py            # vrai téléchargement, du bouton au fichier
tests/iphone/run.sh                  # enregistrement dans Photos, iPhone simulé (Mac)
```
