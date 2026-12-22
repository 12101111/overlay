#!/usr/bin/env python3
# Spdx-License-Identifier: GPL-2.0-or-later
# Regenerate .cargo-checksum.json for a vendored crate extracted from a
# .crate tarball. Run from the crate directory, passing the tarball path.
import hashlib
import json
import os
import sys


def main():
    with open(sys.argv[1], "rb") as crate:
        pkg = hashlib.sha256(crate.read()).hexdigest()
    files = {}
    for root, _, names in os.walk("."):
        for name in names:
            path = os.path.join(root, name)
            relpath = os.path.relpath(path)
            if relpath == ".cargo-checksum.json":
                continue
            with open(path, "rb") as f:
                files[relpath] = hashlib.sha256(f.read()).hexdigest()
    with open(".cargo-checksum.json", "w") as f:
        json.dump({"files": files, "package": pkg}, f)


if __name__ == "__main__":
    main()
