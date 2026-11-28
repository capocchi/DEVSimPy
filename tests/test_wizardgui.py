"""Test script for WizardGUI functionality.

Usage:
    python test_wizardgui.py --autoclose
    python test_wizardgui.py --autoclose 10  # Auto-close after 10s delay
"""

import os  
import builtins
import sys
import types

from ApplicationController import TestApp
from config import UpdateBuiltins # pyright: ignore[reportMissingImports]
from PluginManager import PluginManager
from WizardGUI import (  # type: ignore
	ModelGeneratorWizard,
	_ses_generator_module,
	atomicCode,
	coupledCode,
)

UpdateBuiltins()


def _check_generated_templates():
	"""The generated python templates must be syntactically valid.

	Otherwise the wizard creates an archive whose python module cannot be
	imported, so the visual model is never saved and ``DEVSimPyModel.dat``
	keeps the "Call SaveFile method first!" placeholder.
	"""
	original_kernel = getattr(builtins, "DEFAULT_DEVS_DIRNAME", "PyDEVS")
	try:
		for kernel in ("PyDEVS", "PyPDEVS_221", "PyPDEVS_241", "BrokerDEVS"):
			builtins.DEFAULT_DEVS_DIRNAME = kernel
			compile(atomicCode("TestModel"), "<atomic-model>", "exec")
			compile(coupledCode("TestModel"), "<coupled-model>", "exec")
	finally:
		builtins.DEFAULT_DEVS_DIRNAME = original_kernel


_check_generated_templates()

DEVSIMPY_ICON = getattr(builtins, "DEVSIMPY_ICON", "iconDEVSimPy.ico")
ICON_PATH = getattr(builtins, "ICON_PATH", os.path.join(os.path.dirname(__file__), "..", "devsimpy", "icons"))

app = TestApp(0)
frame = ModelGeneratorWizard(
    parent=None,
    title='Test',
    img_filename=os.path.join(ICON_PATH, DEVSIMPY_ICON)
)


def _check_coupled_ai_support(wizard):
	"""The coupled page must expose an AI button and the apply hook."""
	import wx

	buttons = []

	def walk(window):
		for child in window.GetChildren():
			if isinstance(child, wx.Button):
				buttons.append(child)
			walk(child)

	walk(wizard.pages[2])

	labels = [button.GetLabel() for button in buttons]
	assert "AI Prompt" in labels, labels
	assert hasattr(wizard, "generated_coupled_model")
	assert hasattr(wizard, "generated_coupled_session")
	assert hasattr(wizard, "apply_coupled_structure")
	assert wizard.apply_coupled_structure(object()) == (0, 0)
	### the SES Generator plug-in can drive the coupled page instead
	assert hasattr(wizard, "ses_plugin")
	assert hasattr(wizard, "ses_payload")
	assert hasattr(wizard, "ses_generated")
	assert wizard.ses_payload is None
	assert wizard.ses_generated is False


def _check_ses_generator_resolution():
	"""Only an enabled plug-in exposing the assistant is used."""
	original = sys.modules.get("ses_generator")
	was_enabled = "ses_generator" in PluginManager.enabled_plugin
	fake = types.ModuleType("ses_generator")
	fake.open_ses_assistant = lambda *args, **kwargs: None

	sys.modules["ses_generator"] = fake

	try:
		if not was_enabled:
			PluginManager.enabled_plugin.append("ses_generator")

		assert _ses_generator_module() is fake

		PluginManager.enabled_plugin.remove("ses_generator")
		assert _ses_generator_module() is None
	finally:
		if was_enabled and "ses_generator" not in PluginManager.enabled_plugin:
			PluginManager.enabled_plugin.append("ses_generator")

		if original is None:
			sys.modules.pop("ses_generator", None)
		else:
			sys.modules["ses_generator"] = original


_check_ses_generator_resolution()
_check_coupled_ai_support(frame)

app.RunTest(frame)
