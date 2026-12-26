#!/bin/bash
# Stands in for ar where that does not know iOS's object files. The "archive" is a list for the linker's -filelist.
# usage: ar.sh <flags> <archive> <object files...>
archive=$2
shift 2
for object in "$@"; do
    case $object in
        /*) echo "$object" ;;
        *) echo "$PWD/$object" ;;
    esac
done > "$archive"
