Test pieces for tweak loading, run by hand over SSH (see "Tweaks" in docs/journal.md). Not part of the recipe.

- `hooks.c`: one process per kind of Substrate hook (own function, shared-cache function, Objective-C method).
- `tweak.c`: a tweak that puts a tick after every home-screen name. Link it against Foundation, as real tweaks are.
- `mk4k.py`: gives that tweak the 4 KB segment layout of 2013, which current linkers cannot make.
- `load.c`: loads the libraries named on its command line.
