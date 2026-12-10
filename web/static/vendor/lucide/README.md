# Lucide (browser UMD)

- Source: official Lucide UMD build (`lucide.min.js`)
- Version pinned in file header (currently v1.89.0)
- Loaded once from `_topbar.html` via Flask `static`
- Initialized with `lucide.createIcons()` in `web/static/shell.js`

Do not add a second Lucide script tag on workbench pages.
