#!/bin/sh
# The Jekyll Docker action owns its output. Assemble in a fresh runner-owned directory.
set -eu
rendered=$1
public_data=$2
destination=$3
test -f "$rendered/hyperlens/index.html"
test -f "$public_data/meta.json"
mkdir "$destination"
cp -R "$rendered/." "$destination/"
chmod u+w "$destination/hyperlens"
mkdir "$destination/hyperlens/data"
cp -R "$public_data/." "$destination/hyperlens/data/"
