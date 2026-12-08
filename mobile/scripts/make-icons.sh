#!/bin/sh
# Builds the Android launcher icons and the offline page logo from the brand masters in ../brand.
# Needs rsvg-convert (librsvg) and ImageMagick 7 (`magick`). Run from mobile/: npm run icons
#
#   adaptive foreground  brand/symbol/svg/energy360-buta-dark.svg on a transparent 108 dp canvas
#   adaptive background  colour #08141a (res/values/ic_launcher_background.xml), flat so no PNG needed
#   monochrome           brand/symbol/svg/energy360-buta-white.svg (Android 13 themed icons)
#   legacy square/round  brand/app-icon/energy360-app-icon.svg (round = circle-cropped)
#
# The buta is 46 dp tall of 108 dp: the same 64 % of the 72 dp visible area as in the brand's
# full-bleed app icon, and its farthest point (0.527 x height from the centre) stays inside the
# 66 dp safe circle every launcher mask keeps.
set -eu
cd "$(dirname "$0")/.."
BRAND=../brand
RES=android/app/src/main/res
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

for d in mdpi:1 hdpi:1.5 xhdpi:2 xxhdpi:3 xxxhdpi:4; do
  name=${d%%:*}
  scale=${d#*:}
  out=$RES/mipmap-$name
  mkdir -p "$out"
  canvas=$(awk "BEGIN{printf \"%d\", 108*$scale}")
  buta=$(awk "BEGIN{printf \"%d\", 46*$scale + 0.5}")
  legacy=$(awk "BEGIN{printf \"%d\", 48*$scale}")

  rsvg-convert -h "$buta" "$BRAND/symbol/svg/energy360-buta-dark.svg" -o "$TMP/fg.png"
  magick -size "${canvas}x${canvas}" xc:none "$TMP/fg.png" -gravity center -composite -strip "PNG32:$out/ic_launcher_foreground.png"

  rsvg-convert -h "$buta" "$BRAND/symbol/svg/energy360-buta-white.svg" -o "$TMP/mono.png"
  magick -size "${canvas}x${canvas}" xc:none "$TMP/mono.png" -gravity center -composite -strip "PNG32:$out/ic_launcher_monochrome.png"

  rsvg-convert -w "$legacy" -h "$legacy" "$BRAND/app-icon/energy360-app-icon.svg" -o "$TMP/sq.png"
  magick "$TMP/sq.png" -strip "PNG32:$out/ic_launcher.png"
  half=$(awk "BEGIN{print $legacy/2}")
  magick "$TMP/sq.png" \( -size "${legacy}x${legacy}" xc:none -fill white -draw "circle $half,$half $half,0" \) \
    -compose DstIn -composite -strip "PNG32:$out/ic_launcher_round.png"
done

cp "$BRAND/logo/svg/energy360-logo-small-dark.svg" www/logo.svg
echo "icons written to $RES/mipmap-*/ and www/logo.svg"
