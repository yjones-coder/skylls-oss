# Migrating tracked repositories

Earlier Skylls releases kept git metadata in a `.git` directory inside each
tracked skill root. Current releases keep that metadata under Skylls' own
library directory (`$XDG_DATA_HOME/skylls/repos/`, or `SKYLLS_LIBRARY_DIR/repos/`)
and always call git with `--git-dir` and `--work-tree`. Skylls no longer reads
or writes a `.git` entry in the user's tree, and it no longer writes `.gitignore`.
Ignore rules go into the library git directory's `info/exclude` file.

If a root was already in the Skylls registry, the next `skylls track` creates a
fresh library git directory and a new baseline. The previous history stays in
the old in-tree `.git` for you to inspect yourself. `cd` into the root and run
`git log` will not show Skylls history unless you point git at the library
directory with `--git-dir`. Use Skylls' history tools instead.

A `.git` that Skylls did not create is left untouched. Skylls will refuse to
track a root that already has a foreign `.git` of its own, and will not
clobber a parent repository.

Marketplace clones that Skylls did not create are treated as read-only file
trees. Skylls does not run git in them.
