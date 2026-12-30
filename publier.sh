#!/bin/bash
# Copie docs/ sur la branche gh-pages, avec un numéro de version tiré de son contenu.
set -euo pipefail
cd "$(dirname "$0")"
version=$(git rev-parse --short=10 HEAD:docs)
site=$(mktemp -d)
git fetch --depth 1 origin gh-pages
git worktree add --detach "$site" FETCH_HEAD
trap 'git worktree remove --force "$site"' EXIT
git -C "$site" rm -rq .
git archive HEAD:docs | tar x -C "$site"
sed -i "s/pellicule-dev/pellicule-$version/" "$site/sw.js"
grep -q "'pellicule-$version'" "$site/sw.js"
git -C "$site" add -A
if git -C "$site" diff --cached --quiet; then echo "Déjà en ligne : $version"; exit; fi
git -C "$site" -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -qm "Publie la version $version"
git -C "$site" push origin HEAD:gh-pages
echo "En ligne : $version"
