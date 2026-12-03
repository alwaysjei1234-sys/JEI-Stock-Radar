#!/bin/sh
# Vercel: 0 skips; 1 builds. Compare with the last successful deployment,
# not HEAD^: a skipped/absent intermediate deployment can contain public updates.
previous=${VERCEL_GIT_PREVIOUS_SHA:-}
case "$previous" in
  ''|*[!0-9a-fA-F]*) echo 'Build: previous deployed commit unavailable'; exit 1 ;;
esac
if [ "${#previous}" -ne 40 ] || ! git cat-file -e "$previous^{commit}" 2>/dev/null; then
  # Shallow clones may not contain it. Do not fetch or guess another baseline.
  echo 'Build: previous deployed commit unavailable in checkout'
  exit 1
fi
if git diff --quiet "$previous" HEAD -- remote api vercel.json package.json package-lock.json scripts/vercel-ignore-build.sh; then
  echo 'Skip: public inputs unchanged since successful deployment'
  exit 0
fi
echo 'Build: public inputs changed or comparison failed'
exit 1
