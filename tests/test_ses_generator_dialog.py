"""Tests for the SES Generator assistant dialog lifecycle."""

import os
import sys
from typing import ClassVar

### Paths ---------------------------------------------------------------
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(TESTS_DIR), "devsimpy")
PLUGIN_DIR = os.path.join(PACKAGE_DIR, "plugins")

for directory in (PACKAGE_DIR, PLUGIN_DIR):
	if directory not in sys.path:
		sys.path.insert(0, directory)

import ses_generator


class FakeAssistantDialog:
	"""Record the presentation and destruction methods used by the opener."""

	instances: ClassVar[list] = []

	def __init__(self, *args, **kwargs):
		self.structure_only = kwargs["structure_only"]
		self.generated_structure = {"name": "Coupled"}
		self.generated_payload = {"ses": {"name": "Coupled"}}
		self.output_dir = "output"
		self.shown = False
		self.modal = False
		self.destroyed = False
		self.instances.append(self)

	def Show(self):
		self.shown = True

	def ShowModal(self):
		self.modal = True
		return ses_generator.wx.ID_OK

	def Destroy(self):
		self.destroyed = True

	def _archive(self):
		return "output/Coupled.cmd"


class FakeCloseTarget:
	def __init__(self, is_modal):
		self._is_modal = is_modal
		self._closing = False
		self._pulse_timer = self
		self.stopped = False
		self.destroyed = False
		self.end_code = None

	def Stop(self):
		self.stopped = True

	def IsModal(self):
		return self._is_modal

	def EndModal(self, result):
		self.end_code = result

	def Destroy(self):
		self.destroyed = True


def test_regular_assistant_is_modeless():
	"""Normal SES assistant launches do not block or destroy the window."""
	original_dialog_class = ses_generator.SESAssistantDialog
	ses_generator.SESAssistantDialog = FakeAssistantDialog
	FakeAssistantDialog.instances = []

	try:
		result = ses_generator.open_ses_assistant(object(), parent=object())
	finally:
		ses_generator.SESAssistantDialog = original_dialog_class

	dialog = FakeAssistantDialog.instances[-1]
	try:
		assert result is dialog
		assert dialog.shown
		assert not dialog.modal
		assert not dialog.destroyed
		assert dialog in ses_generator._OPEN_SES_ASSISTANT_DIALOGS
	finally:
		ses_generator._OPEN_SES_ASSISTANT_DIALOGS.discard(dialog)


def test_close_uses_the_matching_lifecycle():
	"""Closing modeless windows destroys them; modal windows end their loop."""
	for is_modal in (False, True):
		dialog = FakeCloseTarget(is_modal)
		ses_generator._OPEN_SES_ASSISTANT_DIALOGS.add(dialog)

		ses_generator.SESAssistantDialog._finish_close(dialog)

		assert dialog._closing
		assert dialog.stopped
		assert dialog not in ses_generator._OPEN_SES_ASSISTANT_DIALOGS
		assert dialog.destroyed is not is_modal
		assert (dialog.end_code == ses_generator.wx.ID_CLOSE) is is_modal


def test_structure_only_assistant_remains_modal():
	"""The model wizard receives the generated structure before destruction."""
	original_dialog_class = ses_generator.SESAssistantDialog
	ses_generator.SESAssistantDialog = FakeAssistantDialog
	FakeAssistantDialog.instances = []

	try:
		result = ses_generator.open_ses_assistant(
			object(),
			parent=object(),
			structure_only=True,
		)
	finally:
		ses_generator.SESAssistantDialog = original_dialog_class

	dialog = FakeAssistantDialog.instances[-1]
	assert dialog.modal
	assert dialog.destroyed
	assert result["structure"] == dialog.generated_structure
	assert result["payload"] == dialog.generated_payload


def test_generated_code_uses_the_builtin_infinity():
	"""A generated atomic model must use INFINITY, not self.INFINITY."""
	code = (
		"class Gen:\n"
		"\tdef timeAdvance(self):\n"
		"\t\treturn self.INFINITY\n"
	)

	assert "return INFINITY" in ses_generator.normalize_infinity_reference(code)

	### literals, comments and a real attribute are preserved
	literal = '"""self.INFINITY"""\n# self.INFINITY\n'
	attribute = "class Gen:\n\tdef __init__(self):\n\t\tself.INFINITY = 1\n"

	assert ses_generator.normalize_infinity_reference(literal) == literal
	assert ses_generator.normalize_infinity_reference(attribute) == attribute

	structure = {
		"submodels": [
			{
				"code": (
					"class Gen:\n"
					"\tdef timeAdvance(self):\n"
					"\t\treturn self.INFINITY\n"
				)
			}
		]
	}
	ses_generator.normalize_submodel_code(structure)

	assert "self.INFINITY" not in structure["submodels"][0]["code"]


if __name__ == "__main__":
	test_regular_assistant_is_modeless()
	test_close_uses_the_matching_lifecycle()
	test_structure_only_assistant_remains_modal()
	test_generated_code_uses_the_builtin_infinity()
	print("\nAll SES Generator dialog tests passed!")
