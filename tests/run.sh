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

# Several cameras in one render, against an API played there
blender -b --factory-startup --python-exit-code 3 -P tests/cameras.py -- "$tmp/p" | grep "CAMERAS OK"

# A test, then the rest of the same render
blender -b --factory-startup --python-exit-code 3 -P tests/test_first.py -- "$tmp/p" | grep "TEST FIRST OK"

# A project: what a .blend cannot hold goes beside it in a ZIP
blender -b --factory-startup --python-exit-code 3 -P tests/project.py -- "$tmp/p" | grep "PROJECT OK"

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
want bad '/tex.png", "files/'
want bad 'Simulation not baked: Cube'
want nocam 'no camera'
# Cameras chosen in the panel: known by name, and then the scene needs none of its own
again() { blender -b --factory-startup --disable-autoexec "$tmp/good/scene.blend" -P paraloncloud/prepare.py -- "$tmp/good/report.json" "$@" > "$tmp/good/log" 2>&1; }
again Camera Side; want good '"errors": []'
again Camera Gone; want good 'no camera called Gone'

# Installed as a person would, it switches on and off
export BLENDER_USER_RESOURCES="$tmp/user"
blender --command extension install-file -r user_default -e "$tmp/src/dist/paraloncloud.zip" | tail -1
blender -b --python-exit-code 3 -P tests/installed.py | grep "INSTALLED OK"
echo "ALL OK"
