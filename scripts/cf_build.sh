#!/usr/bin/env bash
# Cloudflare Pages build: publishes the single-file tracker as the site's index page.
# Pages settings: Build command "bash scripts/cf_build.sh", Build output directory "public".
set -euo pipefail
rm -rf public && mkdir -p public
cp dovolenka.html public/index.html
# family data: keep the page out of search engines
printf '/*\n  X-Robots-Tag: noindex, nofollow\n' > public/_headers
