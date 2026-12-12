# docs/design — what's here

> **Snapshot of 27 Oct (screens) / 31 Oct (kit). The live app's `services/production/api/static/` and templates are the source of truth.**
> The app has changed since; where an image or a kit file disagrees with the app, the app is right. The templates are in `services/production/api/templates/`.

Read `docs/product/scope_engineering_handoff_v1.md` first. If an image, a kit file or a canvas note disagrees with it, the handoff wins.

| Folder | What it is |
|---|---|
| `screens/` | Every artboard of the prototype as finally designed (27 Oct): the journey, the Scope (home, four chapters, 12 facts), edge states, desktop, motion strips, parts. Fonts in the images are stand-ins; the real fonts are IBM Plex Sans, IBM Plex Mono and Source Serif 4 |
| `scope-kit/` | The engineering kit from Claude Design: `tokens.css`, `components.css`, `components.html`, `motion.css`, `scope-geometry.js` and one Jinja template per screen in `screens/`. Open `components.html` in a browser. The filled previews its README mentions were never added to the repo |

**Two places where the kit is not what to build:**
- **Calculating:** the kit's README describes polling every 2 s. Don't poll; handoff §7 (decision D1) says how it works.
- **Routes:** the kit's README proposes routes; handoff §5 has the ones to use.

The live references are the two Claude Design canvases, **"PlusEV Scope Prototype"** (press Play) and **"PlusEV Scope Design System"**. Ask the founder to share them with you.

## No new PNGs in git

Don't add images to `screens/` or anywhere else in the repo. A design image goes on the Claude Design canvas, linked from the ticket, or is attached to the Jira ticket itself. Git keeps every image forever and the repo only grows.

The images already here stay as they are: history is not rewritten to remove them.
