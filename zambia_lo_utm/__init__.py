# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Zambia Lo <-> UTM converter - QGIS plugin entry point."""


def classFactory(iface):  # noqa: N802 (QGIS API name)
    from .plugin import ZambiaLoUtmPlugin
    return ZambiaLoUtmPlugin(iface)
