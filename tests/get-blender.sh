#!/bin/sh
# For the workflows: sh tests/get-blender.sh 4.5 4.5.18
# The file is checked against the sums Blender publishes beside it.
set -e
name="blender-$2-linux-x64"
base="https://download.blender.org/release/Blender$1"
cd "$RUNNER_TEMP"
curl -sSfLO "$base/$name.tar.xz"
curl -sSfL "$base/blender-$2.sha256" | grep " $name.tar.xz\$" | sha256sum -c -
tar xf "$name.tar.xz"
echo "$RUNNER_TEMP/$name" >> "$GITHUB_PATH"
sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends libegl1 libgl1 libsm6 libxfixes3 libxi6 libxkbcommon0 libxrender1 libxxf86vm1 > /dev/null
