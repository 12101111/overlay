# deepseek-harness: pnpm offline build notes

This ebuild installs the published `@deepseek-ai/dsh` CLI and assembles its
runtime `node_modules` from the npm tarballs listed in `NPMPKGS`.  No network
access is needed after `emerge --fetch`:

1. `src_unpack` extracts only the `@deepseek-ai/dsh` tarball (`S=package/`).
2. `src_compile` creates `WORKDIR/npm-registry` by symlinking every dependency
   tarball into the layout a registry would serve
   (`<name>/-/<basename>-<version>.tgz`).
3. `pnpm install --frozen-lockfile --prod` runs with
   `--config.registry=file://${WORKDIR}/npm-registry`.

## Why not pnpm's native offline mode?

pnpm's `--offline` only reads its content-addressable store; it does not read
loose `.tgz` files.  Two shortcuts that look plausible do not work:

* `pnpm store add foo.tgz` stores the tarball under a `file:` package id, so a
  later `pnpm install --offline --frozen-lockfile` still reports
  `ERR_PNPM_NO_OFFLINE_TARBALL` for the registry package.
* Rewriting every `resolution` entry in `pnpm-lock.yaml` to
  `{integrity: ..., tarball: file:...}` is rejected with
  `ERR_PNPM_RESOLUTION_SHAPE_MISMATCH` ("a registry-style dependency path is
  backed by a non-registry resolution").

A `file://` registry is the supported way to feed downloaded tarballs to
`pnpm install` without a store.  The lockfile must stay registry-shaped, and
`--frozen-lockfile` makes pnpm skip metadata resolution entirely.

pnpm 12 also verifies `minimumReleaseAge` against registry metadata before it
installs.  A file registry cannot answer those metadata requests, so the
ebuild passes `--config.minimumReleaseAge=0`.  The exact versions are already
pinned by the ebuild version, the lockfile, and the distfile hashes; release
age is a publication-time policy and has no meaning for an offline rebuild.
Likewise `--ignore-scripts` keeps package install scripts away from the
network.  Every native object dsh needs is compiled explicitly instead — see
"Native objects are compiled from source" below.

## Native objects are compiled from source

The npm release ships prebuilt ELF binaries for a few platforms only, so the
ebuild compiles each of them from source and then deletes the corresponding
prebuilt npm platform packages.  The LibreOfficeKit engine is the one
exception: it has no buildable sources in the release, so it is installed as
published (see below).

* `node-pty/build/Release/pty.node`: sources in the npm tarball's own `src/unix/pty.cc`. Build using `node-gyp rebuild`.
* `sharp/src/build/Release/sharp-<plat>-<ver>.node`: sources in the npm tarball's own `src/*.cc`. Build using `node-gyp rebuild --directory=src` with `SHARP_FORCE_GLOBAL_LIBVIPS=1`, linked against `media-libs/vips`.
* `@deepseek-ai/node-addon-system-linux-<arch>/bin/{landlock-run,glibc\|musl/system.node}`: sources from the upstream archive (`native/system/packages/entry/src/*.c`), build static launcher and Node-API `flock` addon with system `cc`.
* `node-addon-require-builtin/build/napi/napi-v9-linux-<arch>-<libc>/require_builtin.node`: sources from `packages/native` of `dsh-node-addon-require-builtin`, build using `node-gyp rebuild` and needs `node-addon-api` 8.x.
* `@vscode/ripgrep-linux-<arch>/bin/rg`: symlink to `sys-apps/ripgrep`'s `/usr/bin/rg`

Dropped rather than built, because no Linux code path loads them or their sources do not exist:

* `koffi` / `@koromix/*` — imported only inside Win32 helpers
  (`GetFileSecurityW`, `MoveFileExW`, `user32` enumeration).
* `sherpa-onnx-*` — the sensevoice speech provider imports it in a worker; the
  optional feature reports itself unavailable instead.

Kept as published, because upstream ships them as the engine behind the Office
skill and there is no source to build them from (MPL-2.0, hence the license):

* `@deepseek-ai/libreoffice-kit-linux-<arch>-glibc` for glibc amd64/arm64: a
  LibreOfficeKit bundle (`bin/dsoffice`, a 229 MiB executable on x64, plus
  `program/`).  Its only shared library dependencies are `libc`, `libm`,
  `libz`, `libdl`, `librt` and `libpthread`, so it needs no extra `RDEPEND`.
* `@deepseek-ai/libreoffice-kit-wasm` everywhere else (musl/uclibc, other
  arches): the portable WASM build of the same engine, 152 MiB unpacked.

`@deepseek-ai/libreoffice-kit` 0.2.5 picks one of them at runtime: it maps the
host to `linux-<arch>-glibc` (needs glibc >= 2.28) or falls back to the WASM
package, and pins both to exactly 0.2.4.  Only the native packages are in
`pnpm-lock.yaml` (as optional dependencies), so pnpm installs the engine on
glibc and nothing on musl; `install_libreoffice_wasm_engine()` therefore
unpacks the WASM tarball into `node_modules/@deepseek-ai/` on other hosts.
`@deepseek-ai/libreoffice-kit` itself also ships
`frame-forwarding/prebuilds/{darwin,win32}-*` addons, which no Linux path
loads.

`node-addon-require-builtin` only has `linux-x64`, `linux-arm64`, `darwin-*`
and `win32` runtime sources upstream; on loong/riscv the addon is skipped and
the loader's fallback applies.

0.3.0 depends on `node-addon-require-builtin@^0.1.10`, but 0.1.10 was never
pushed to the public repository (its last commit is `release: 0.1.9`).  The
ebuild therefore builds the 0.1.9 sources; comparing the two published
prebuilt addons shows the only native difference is one extra Electron runtime
fingerprint (`44.11.5`), and the Node-API exports the loader validates
(`requireBuiltin`, `isAllowedInternalId`, `getNativeBindingInfo`) and the
`build/napi/napi-v9-<platform>` layout are unchanged.

Two consequences for maintenance: the node-pty patch from the upstream archive
(`patches/node-pty@1.2.0-beta.15.patch`) is applied before the build, and the
`sharp` USE flag (default on) pulls in `media-libs/vips`; without a libvips
new enough for sharp (>= 8.18.7) or on an arch where it is not keyworded,
build with `USE=-sharp` and image attachments report the feature as
unavailable.

## Regenerating for a new release

The generated inputs are `pnpm-lock.yaml` and the `NPMPKGS` list.  For a new
`@deepseek-ai/dsh` version:

```sh
mkdir -p /tmp/dsh-lock && cd /tmp/dsh-lock
curl -LO https://registry.npmjs.org/@deepseek-ai/dsh/-/dsh-<version>.tgz
tar xzf dsh-<version>.tgz
cd package
# --config.registry overrides any npm/pnpm mirror in the user config: mirrors
# lag behind on `next` releases and then resolve older versions.
pnpm install --lockfile-only --prod \
	--config.registry=https://registry.npmjs.org/ \
	--config.minimumReleaseAge=0
cp pnpm-lock.yaml ${OVERLAY}/dev-util/deepseek-harness/files/
```

Then regenerate the three package lists from the lockfile: `NPMPKGS` holds
what is identical on every platform, `NPMPKGS_X64` and `NPMPKGS_ARM64` hold the
entries `pnpm-lock.yaml` restricts with `os`/`cpu`.  Both libcs stay in a list
so one distfile set serves glibc and musl; only the LibreOfficeKit engine is
split per libc, because the native bundles are 96-100 MiB each.

```python
import yaml
d = yaml.safe_load(open("pnpm-lock.yaml"))
ENGINE = ("@deepseek-ai/libreoffice-kit-linux-", "@deepseek-ai/libreoffice-kit-wasm")
def ok(v, wanted, field):
    f = v.get(field)
    if not f:
        return True
    f = [str(x) for x in f]
    if any(x.startswith("!") for x in f):
        return all("!" + w not in f for w in wanted)
    return any(w in f for w in wanted)
buckets = {"universal": [], "x64": [], "arm64": []}
for key, meta in d["packages"].items():
    name, _, ver = key.rpartition("@")
    if name.startswith(ENGINE):        # handled by the ebuild, see above
        continue
    if not ok(meta, ("linux",), "os"):
        continue
    x64, arm64 = ok(meta, ("x64",), "cpu"), ok(meta, ("arm64",), "cpu")
    bucket = "universal" if x64 and arm64 else "x64" if x64 else "arm64" if arm64 else None
    if bucket is None:                 # arm/ia32/ppc64/... builds are not keyworded
        continue
    base = name.split("/")[-1]
    buckets[bucket].append(f"https://registry.npmjs.org/{name}/-/{base}-{ver}.tgz")
for bucket, urls in buckets.items():
    print(f"# {bucket} ({len(urls)})")
    print("\n".join(sorted(urls)))
```

The SRC_URI lists them behind `amd64?`/`arm64?`/`elibc_glibc?` conditionals, so
portage fetches only the tarballs pnpm resolves for that host, while manifest
generation (which resolves conditionals with `matchall`) still records every
variant.  No extra flag is needed when regenerating `Manifest`.

The tarballs for per-platform npm packages (`@img/sharp-*`, `@koromix/*`,
`@vscode/ripgrep-*`, `node-addon-* -linux-*`, `sherpa-onnx-*`,
`@deepseek-ai/libreoffice-kit-linux-*`) still have to stay in the lists even
though the ebuild deletes most of them after the install: `pnpm install
--frozen-lockfile` fetches every optional dependency that matches the build
host, and the local registry has to answer.  A missing optional dependency is
only a warning (pnpm prints `could not be fetched ... Excluding it`), which is
what keeps a musl host working when the glibc engine is not in the registry.

Counts for 0.3.0-rc.4: `NPMPKGS` 675 (105 MiB), `NPMPKGS_X64` 11 (34 MiB),
`NPMPKGS_ARM64` 11 (37 MiB), plus one LibreOfficeKit engine (100 MiB on x64
glibc, 96 MiB on arm64 glibc, 46 MiB WASM).  That makes a glibc amd64 build
239 MiB, musl amd64 185 MiB, glibc arm64 238 MiB and musl arm64 188 MiB.  The
CLI tarball, the source archive, the require-builtin archive and the
`node-addon-api` headers are four more distfiles; `Manifest` carries 704
entries (every arch and libc variant).

pnpm is a runtime dependency as well, because `dsh plugin` forwards its
arguments to pnpm.  A test install of this closure made no `AF_INET` socket
connections (verified with strace) and `dsh --profile web|headless
--dump-config` composed both profiles successfully.

The JavaScript stays the published artifact.  Rebuilding the whole monorepo
from source would additionally need its ~1,700 dev dependencies plus the
TypeScript, Web and Desktop toolchains, which is not what the npm release
ships; only the native objects are compiled here.
