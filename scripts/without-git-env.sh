#!/bin/sh
# Run a command without git's repository variables. Git hooks export them
# (GIT_DIR, GIT_INDEX_FILE, ...), and any git call that inherits them acts on the
# hook's repository instead of the one in its working directory.
unset $(git rev-parse --local-env-vars)
exec "$@"
