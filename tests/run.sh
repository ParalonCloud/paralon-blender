#!/bin/sh
# All tests, with the blender in PATH. No network is used.
set -e
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -r . "$tmp/src"; sh "$tmp/src/build.sh"

# Connecting: the module without bpy
mkdir "$tmp/p"; cp -r paraloncloud "$tmp/p/paraloncloud_t"; : > "$tmp/p/paraloncloud_t/__init__.py"
blender -b --factory-startup --python-exit-code 3 -P tests/connect.py -- "$tmp/p" | grep "CONNECT OK"

# Packing: what goes into the file, and what is named as missing
want() { grep -qF "$2" "$tmp/$1/report.json" || { echo "$1: want $2"; cat "$tmp/$1/report.json"; exit 1; }; }
for kind in good bad nocam; do
  d="$tmp/$kind"; mkdir "$d"
  blender -b --factory-startup --python-exit-code 3 -P tests/make_scene.py -- "$d" $kind > "$d/log" 2>&1 || { tail -20 "$d/log"; exit 1; }
  blender -b --factory-startup --disable-autoexec "$d/scene.blend" -P paraloncloud/prepare.py -- "$d/report.json" > "$d/log" 2>&1 || true
  test -s "$d/report.json" || { tail -20 "$d/log"; exit 1; }
  rm -f "$d/tex.png" "$d/lib.blend"
  blender -b --factory-startup "$d/scene.blend" -P tests/check.py | grep "CHECK libs 0 local True packed \['tex.png'\]"
done
want good '"errors": [], "warnings": []'
want bad 'File not found: gone'
want bad 'not sent: seq'
want bad 'Simulation not baked: Cube'
want nocam 'no camera'

# Installed as a person would, it switches on and off
export BLENDER_USER_RESOURCES="$tmp/user"
blender --command extension install-file -r user_default -e "$tmp/src/dist/paraloncloud.zip" | tail -1
blender -b --python-exit-code 3 -P tests/installed.py | grep "INSTALLED OK"
echo "ALL OK"
