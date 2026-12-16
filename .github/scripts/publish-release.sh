#!/usr/bin/env bash
# Publish the release of a version that was just pushed to main, once, with the installer attached.
#   publish-release.sh <tag> <commit-sha> <notes-file> <file>...
# Needs GH_TOKEN (contents: write) and GH_REPO (owner/name). Used by build-windows.yml.
#
# Does nothing when the tag already has a published release (a hand-pushed tag, an earlier run).
# Otherwise: make (or reuse) a draft release aimed at <commit-sha>, attach the files with
# attach-to-draft-release.sh, then publish it: publishing is what creates the tag, at that commit,
# so the release is never visible without its installer. A tag made this way by GITHUB_TOKEN does
# not start another workflow run.
set -euo pipefail
tag="$1"; sha="$2"; notes="$3"; shift 3
[ -s "$notes" ] || { echo "no release notes: $notes" >&2; exit 1; }
[ "$#" -gt 0 ] || { echo "no files to attach" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)

find_release() {
  gh api --paginate "repos/$GH_REPO/releases?per_page=100" \
    | jq -r --arg t "$tag" '.[] | select(.tag_name == $t) | "\(.id) \(.draft)"' | sed -n 1p
}

found=$(find_release)
if [ -n "$found" ] && [ "${found##* }" != "true" ]; then
  echo "the release of $tag is already published; nothing to do"
  exit 0
fi
if gh api "repos/$GH_REPO/git/ref/tags/$tag" >/dev/null 2>&1; then
  echo "the tag $tag already exists (without a published release); not touching it" >&2
  exit 1
fi

if [ -z "$found" ]; then
  id=$(gh api -X POST "repos/$GH_REPO/releases" -f tag_name="$tag" -f target_commitish="$sha" \
         -f name="moum_player $tag" -F draft=true -F body=@"$notes" --jq .id)
else
  id=${found%% *}
  gh api -X PATCH "repos/$GH_REPO/releases/$id" -f target_commitish="$sha" \
    -f name="moum_player $tag" -F body=@"$notes" >/dev/null
fi
echo "draft release id: $id"

RELEASE_ID="$id" bash "$here/attach-to-draft-release.sh" "$tag" "$@"

# never publish a release without its installer
n=$(gh api "repos/$GH_REPO/releases/$id" --jq '[.assets[] | select(.name | endswith("-Setup.exe"))] | length')
[ "$n" -gt 0 ] || { echo "the draft $id has no Setup.exe attached; not publishing" >&2; exit 1; }

gh api -X PATCH "repos/$GH_REPO/releases/$id" -F draft=false -f make_latest=true >/dev/null
echo "published $tag"
