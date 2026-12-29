#!/usr/bin/env bash
# Builds todo-web: packages/web -> target/todo_web.wasm, then web/dist via packages/web_build.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

mkdir -p target
rm -rf web/dist && mkdir -p web/dist

blood build todo.web.bw_root \
  -o target/todo_web.wasm \
  --emit cdylib \
  --target wasm32-unknown-unknown \
  --opt z

blood run todo.web_build.main

shopt -s nullglob
wasm=(web/dist/assets/*.wasm)
js=(web/dist/assets/*.js)
css=(web/dist/assets/*.css)
if [[ ! -f web/dist/index.html || ${#wasm[@]} -eq 0 || ${#js[@]} -eq 0 || ${#css[@]} -eq 0 ]]; then
  echo "build-web: missing output in web/dist" >&2
  exit 1
fi

if ! grep -q 'href="/assets/' web/dist/index.html; then
  echo "build-web: index.html does not reference absolute /assets/ URLs" >&2
  exit 1
fi

echo "web/dist:"
printf '  %8d  %s\n' "$(stat -c%s web/dist/index.html)" "web/dist/index.html"
for f in "${wasm[@]}" "${js[@]}" "${css[@]}"; do
  printf '  %8d  %s\n' "$(stat -c%s "$f")" "$f"
done
