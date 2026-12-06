#!/bin/bash
# The four checked videos' meshes (kept tracks, poses, cameras, the server's lines and the mesh), frozen as they were
# found on Dec 5, 2026, which evalbeta.py's by-eye labels are of: from the server into out/ (165 MB).
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out
scp -q bouldermesh:bouldermesh/data/experiments/betaeval-2026-12-05.tar.gz out/
tar xzf out/betaeval-2026-12-05.tar.gz -C out
rm out/betaeval-2026-12-05.tar.gz
