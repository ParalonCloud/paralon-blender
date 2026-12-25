#!/bin/sh
# The add-on and the index of it, in dist/. Needs blender in PATH.
set -e
cd "$(dirname "$0")"
rm -f dist/*.zip dist/index.json; mkdir -p dist
blender --command extension validate paraloncloud
blender --command extension build --source-dir paraloncloud --output-filepath dist/paraloncloud.zip
blender --command extension server-generate --repo-dir dist
test -s dist/paraloncloud.zip && test -s dist/index.json
