#!/bin/sh
# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
# Build zambia_lo_utm-<version>.zip for plugins.qgis.org (plugin folder at the zip root).
set -e
cd "$(dirname "$0")"
VERSION=$(sed -n 's/^version=//p' zambia_lo_utm/metadata.txt)
OUT="zambia_lo_utm-$VERSION.zip"
rm -f "$OUT"
find zambia_lo_utm -name __pycache__ -prune -exec rm -rf {} +
zip -rqX "$OUT" zambia_lo_utm -x '*/__pycache__/*' '*.pyc' '*/.*' '*~' '*.bak'
echo "Wrote $OUT"
