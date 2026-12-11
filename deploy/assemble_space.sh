#!/usr/bin/env bash
# Assemble the tree that is pushed to the Hugging Face Space: the committed files the image needs,
# plus the Space README. CI builds the image from this tree, so it is what Hugging Face builds.
#
#   bash deploy/assemble_space.sh <empty-output-dir>
set -euo pipefail

out=${1:?usage: assemble_space.sh <empty-output-dir>}
root=$(cd "$(dirname "$0")/.." && pwd)
if [ -n "$(ls -A "$out" 2>/dev/null)" ]; then
  echo "error: $out is not empty" >&2
  exit 1
fi
mkdir -p "$out"

git -C "$root" archive HEAD -- \
  Dockerfile .dockerignore sql \
  backend/pyproject.toml backend/uv.lock backend/app \
  frontend/index.html frontend/package.json frontend/package-lock.json frontend/vite.config.ts \
  frontend/tsconfig.json frontend/tsconfig.app.json frontend/tsconfig.node.json frontend/tsconfig.e2e.json \
  frontend/tailwind.config.ts frontend/postcss.config.js frontend/src |
  tar -x -C "$out"
cp "$root/deploy/space-README.md" "$out/README.md"

# The Space always runs in demo mode; a Space variable named STATLENS_DEMO overrides this.
printf '\n# Public demo limits (docs/deploy.md).\nENV STATLENS_DEMO=1\n' >>"$out/Dockerfile"

# Hugging Face refuses files over 10 MB, and binaries, unless they are stored with LFS or Xet.
bad=0
while IFS= read -r -d '' file; do
  if [ "$(wc -c <"$file")" -gt $((10 * 1024 * 1024)) ]; then
    echo "error: over 10 MB: $file" >&2
    bad=1
  elif [ -s "$file" ] && ! grep -qI '' "$file"; then
    echo "error: binary file: $file" >&2
    bad=1
  fi
done < <(find "$out" -type f -print0)
[ "$bad" -eq 0 ]

echo "Space tree: $(find "$out" -type f | wc -l) files, $(du -sh "$out" | cut -f1) in $out"
