Third-party files, copied unchanged from npm so that the app works offline and without a build step.

| Folder | Package | Version | License |
| --- | --- | --- | --- |
| quill | quill (dist/quill.js, dist/quill.snow.css) | 2.0.3 | BSD-3-Clause, see quill/LICENSE |
| joint | @joint/core (dist/joint.min.js) | 4.3.5 | MPL-2.0, see joint/LICENSE |
| fonts | @fontsource/instrument-serif (latin 400) | 5.3.1 | SIL OFL 1.1, see fonts/OFL.txt |
| codemirror | codemirror (lib/, mode/ for 17 languages, addon/mode/simple.js, addon/edit/matchbrackets.js) | 5.65.21 | MIT, see codemirror/LICENSE |
| mathlive | mathlive (mathlive.min.mjs, fonts/) | 0.112.1 | MIT, see mathlive/LICENSE |

Quill 2.0.3 has a known XSS issue in `getSemanticHTML()` (GHSA-v3m3-f69x-jf25). PaperOS never calls it: it reads the editor's Delta instead.
