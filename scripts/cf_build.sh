#!/usr/bin/env bash
# Cloudflare Pages build: publishes the single-file tracker as the site's index page.
# Pages settings: Build command "bash scripts/cf_build.sh", Build output directory "public".
set -euo pipefail
rm -rf public && mkdir -p public
cp dovolenka.html public/index.html
# real icon files too: some browsers ask for /favicon.ico or ignore data: icons
cp site/icons/favicon.ico public/favicon.ico
cp site/icons/apple-touch-icon.png public/apple-touch-icon.png
cp site/icons/palm-192.png public/icon-192.png
cp site/icons/palm.svg public/icon.svg
# family data: keep the page out of search engines
printf '/*\n  X-Robots-Tag: noindex, nofollow\n' > public/_headers
