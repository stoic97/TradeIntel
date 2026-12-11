# static/ — what is vendored, which version, under which licence

Everything under `static/` is served by the app at `/static/`. Most of it is ours: the
stylesheets in `css/`, `js/dwell.js`, `js/motion.js` and the icons in `icons/`. The files
below are not ours. Each has a version and a licence, and the licence text is in this folder.

When a vendored file is replaced, update its row here in the same commit.

## htmx

| File | Version | Licence | Licence text |
|---|---|---|---|
| `js/htmx.min.js` | htmx 2.0.4 | Zero-Clause BSD (0BSD) | `js/htmx-LICENSE.txt` |

The file is byte for byte `dist/htmx.min.js` from the npm package `htmx.org@2.0.4` (50,917
bytes, sha256 `e209dda5c8235479f3166defc7750e1dbcd5a5c1808b7792fc2e6733768fb447`). Inside the
minified code the version reads `version:"2.0.4"`. `js/htmx-LICENSE.txt` is the `LICENSE` file
of the same npm package, identical to the one at the `v2.0.4` tag of
github.com/bigskysoftware/htmx.

## Fonts

| Files | Family | Version (the font's own) | Licence | Licence text |
|---|---|---|---|---|
| `fonts/IBMPlexSans-latin.woff2`, `fonts/IBMPlexSans-latin-ext.woff2` | IBM Plex Sans (variable, 400–600) | 3.201 | SIL Open Font License 1.1 | `fonts/IBMPlex-OFL.txt` |
| `fonts/IBMPlexMono-Regular-latin.woff2`, `fonts/IBMPlexMono-Regular-latin-ext.woff2` | IBM Plex Mono 400 | 2.3 | SIL Open Font License 1.1 | `fonts/IBMPlex-OFL.txt` |
| `fonts/IBMPlexMono-Medium-latin.woff2`, `fonts/IBMPlexMono-Medium-latin-ext.woff2` | IBM Plex Mono 500 | 2.3 | SIL Open Font License 1.1 | `fonts/IBMPlex-OFL.txt` |
| `fonts/IBMPlexMono-SemiBold-latin.woff2`, `fonts/IBMPlexMono-SemiBold-latin-ext.woff2` | IBM Plex Mono 600 | 2.3 | SIL Open Font License 1.1 | `fonts/IBMPlex-OFL.txt` |
| `fonts/SourceSerif4-latin.woff2`, `fonts/SourceSerif4-latin-ext.woff2` | Source Serif 4 (variable, 400–600) | 4.004 | SIL Open Font License 1.1 | `fonts/SourceSerif4-OFL.txt` |

The version is the one each file states about itself: the version string in its `name`
table, which matches `head.fontRevision` (read with fontTools on 10 Dec 2026). The files came
from Google Fonts' `css2` API (IBM Plex Sans v23, IBM Plex Mono v20, Source Serif 4 v15 in
Google's numbering); `fonts/README.md` says how and when, and why each face is split in two.

`fonts/IBMPlex-OFL.txt` is IBM's `LICENSE.txt`, unchanged: the file at the root of
github.com/IBM/plex, identical to the `LICENSE.txt` in IBM's `@ibm/plex-sans` and
`@ibm/plex-mono` 1.1.0 packages. `fonts/SourceSerif4-OFL.txt`, in the repo since the fonts
were first self-hosted, is the same licence under Adobe's copyright notice for Source Serif 4.
