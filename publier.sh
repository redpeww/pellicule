#!/bin/bash
# Copie docs/ sur la branche gh-pages, avec un numéro de version tiré de son contenu.
set -euo pipefail
cd "$(dirname "$0")"
version=$(git rev-parse --short=10 HEAD:docs)
site=$(mktemp -d)
git fetch --depth 1 origin gh-pages
git worktree add --detach "$site" FETCH_HEAD
trap 'git worktree remove --force "$site"' EXIT

changed() {
  git -C "$site" add -A
  ! git -C "$site" diff --cached --quiet
}
publish() {
  git -C "$site" -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
    commit -qm "$1"
  git -C "$site" push origin HEAD:gh-pages
}

# Le moteur d'abord : l'écran suivant peut en avoir besoin, et GitHub sert l'ancien pendant dix minutes.
git archive HEAD:docs pellicule.py mp3.js | tar x -C "$site"
if changed; then
  publish "Publie le moteur $version"
  sleep "${ATTENTE:-720}"
fi

git -C "$site" rm -rq .
git archive HEAD:docs | tar x -C "$site"
for file in sw.js index.html app.js style.css; do
  sed -i "s/pellicule-dev/pellicule-$version/" "$site/$file"
  grep -q "pellicule-$version" "$site/$file"
done
if ! changed; then echo "Déjà en ligne : $version"; exit; fi
publish "Publie la version $version"
echo "En ligne : $version"
