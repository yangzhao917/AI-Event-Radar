import { copyFileSync } from "node:fs";

// Serve the pinned browser bundle locally under the site's self-only CSP.
copyFileSync(
  "node_modules/masonry-layout/dist/masonry.pkgd.min.js",
  "web/masonry.js",
);
