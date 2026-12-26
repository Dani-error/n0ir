#!/bin/bash
# Stands in for ar where that does not know iOS's object files: the "archive" is a list for the linker's -filelist.
shift           # r, c, ...
out=$1
shift
for f in "$@"; do case $f in /*) echo "$f" ;; *) echo "$PWD/$f" ;; esac; done > "$out"
