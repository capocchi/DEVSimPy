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


def _check_atomic_experimental_frame_archive(wizard):
	"""The wizard stores a validated Experimental Frame in the generated .amd."""
	import hashlib
	import shutil
	import tempfile
	import wx
	import AtomicModelValidator as validator

	work = tempfile.mkdtemp(prefix="wizard_ef_")
	archive = os.path.join(work, "RenamedModel.amd")
	source = '''# -*- coding: utf-8 -*-
from DomainInterface import DomainBehavior


class GeneratedModel(DomainBehavior):
\tdef __init__(self):
\t\tDomainBehavior.__init__(self)
\t\tself.initPhase("IDLE", 1.0)

\tdef extTransition(self, *args):
\t\treturn self.getState()

\tdef intTransition(self):
\t\treturn self.getState()

\tdef outputFnc(self):
\t\treturn {}

\tdef timeAdvance(self):
\t\treturn self.getSigma()

\tdef finish(self, msg):
\t\tpass
'''
	components = validator.deterministic_experimental_frame_components()
	metadata = {
		"version": validator.EF_METADATA_VERSION,
		"source_sha256": "stale-digest",
		"model_label": "GeneratedModel",
		"model_class": "GeneratedModel",
		"inputs": 1,
		"outputs": 1,
		"ef_components": components,
		"used_ai": False,
		"duration": 1.0,
	}

	grid_sizer = (
		wizard.pages[1]
		.sizer.GetItem(2)
		.GetSizer()
		.GetItem(0)
		.GetSizer()
		.GetItem(0)
		.GetSizer()
	)
	file_sizer = grid_sizer.GetItem(9).GetSizer()
	if isinstance(file_sizer, wx.BoxSizer):
		filebrowse_python = file_sizer.GetItem(0).GetWindow()
	else:
		filebrowse_python = grid_sizer.GetItem(9).GetWindow()
	filebrowse_plugin = grid_sizer.GetItem(11).GetWindow()
	filebrowse_model = wizard.pages[3].sizer.GetItem(2).GetWindow()
	label_control = grid_sizer.GetItem(1).GetWindow()

	saved_label = label_control.GetValue()
	saved_model_path = filebrowse_model.GetValue()
	saved_python_path = filebrowse_python.GetValue()
	saved_plugin_path = filebrowse_plugin.GetValue()
	saved_has_plugin_path = hasattr(wizard, "plugin_path")
	saved_plugin_path_attr = getattr(wizard, "plugin_path", "")
	saved_attributes = (
		wizard.type,
		wizard.label,
		wizard.model_path,
		wizard.python_path,
		saved_plugin_path_attr,
		wizard.generated_code,
		wizard.generated_experimental_frame_metadata,
	)

	try:
		wizard.type = "Atomic"
		wizard.generated_code = source
		wizard.generated_experimental_frame_metadata = metadata
		label_control.SetValue("GeneratedModel")
		filebrowse_model.SetValue(archive, 0)
		filebrowse_python.SetValue("", 0)
		filebrowse_plugin.SetValue("", 0)

		assert wizard.on_finished(None) is True

		expected_source = source.replace("GeneratedModel", "RenamedModel")
		stored = validator.read_experimental_frame_metadata(archive)
		assert stored is not None
		assert stored["source_sha256"] == hashlib.sha256(
			expected_source.encode("utf-8")
		).hexdigest()
		assert stored["model_class"] == "RenamedModel"
		assert stored["model_label"] == "GeneratedModel"
		assert stored["ef_components"] == components
	finally:
		label_control.SetValue(saved_label)
		filebrowse_model.SetValue(saved_model_path, 0)
		filebrowse_python.SetValue(saved_python_path, 0)
		filebrowse_plugin.SetValue(saved_plugin_path, 0)
		(
			wizard.type,
			wizard.label,
			wizard.model_path,
			wizard.python_path,
			wizard.plugin_path,
			wizard.generated_code,
			wizard.generated_experimental_frame_metadata,
		) = saved_attributes
		if not saved_has_plugin_path:
			del wizard.plugin_path
		shutil.rmtree(work, ignore_errors=True)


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
_check_atomic_experimental_frame_archive(frame)

app.RunTest(frame)
