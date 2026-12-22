# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""QGIS plugin class: toolbar button and menu entry for the converter dialog."""

import os

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

MENU = "&Zambia Lo / UTM"


class ZambiaLoUtmPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None

    def initGui(self):  # noqa: N802 (QGIS API name)
        icon = QIcon(os.path.join(os.path.dirname(__file__), "icon.png"))
        self.action = QAction(icon, "Zambia Lo ↔ UTM converter", self.iface.mainWindow())
        self.action.setToolTip("Convert coordinates between Zambia Lo23-Lo33 and UTM 34S/35S/36S")
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu(MENU, self.action)

    def unload(self):
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None
        if self.action is not None:
            self.iface.removePluginVectorMenu(MENU, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None

    def run(self):
        if self.dialog is None:
            from .ui.dialog import ConverterDialog
            self.dialog = ConverterDialog(self.iface)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
