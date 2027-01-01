# -*- coding: utf-8 -*- # noqa: UP009

"""Tests for the Experimental Frame support in the library tree.

Run with:
    python tests/test_librarytree.py --autoclose
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
	sys.path.insert(0, PROJECT_ROOT)

from ApplicationController import TestApp

import wx

import AtomicModelValidator as validator
from ExperimentalFramePreviewGUI import ExperimentalFramePreviewFrame
from LibraryTree import (
	LibraryTree,
	build_library_experimental_frame,
	experimental_frame_hover_text,
	read_library_experimental_frame,
)

app = TestApp(0)

MODEL_SOURCE = '''# -*- coding: utf-8 -*-
from DomainInterface import DomainBehavior


class LibraryEFModel(DomainBehavior):
	"""Atomic model used by the library Experimental Frame tests."""

	def __init__(self):
		DomainBehavior.__init__(self)
		self.initPhase("IDLE", 1.0)

	def extTransition(self, *args):
		return self.getState()

	def intTransition(self):
		return self.getState()

	def outputFnc(self):
		return {}

	def timeAdvance(self):
		return self.getSigma()

	def finish(self, msg):
		pass
'''


def _make_atomic_archive(directory, label, with_ef=True, used_ai=False):
	"""Create a minimal atomic `.amd` archive for ``label``."""
	source = MODEL_SOURCE.replace("LibraryEFModel", label)
	archive = os.path.join(directory, f"{label}.amd")

	with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
		zf.writestr(f"{label}.py", source.encode("utf-8"))
		zf.writestr("DEVSimPyModel.dat", b"")

		if with_ef:
			payload = {
				"version": validator.EF_METADATA_VERSION,
				"source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
				"model_label": label,
				"model_class": label,
				"inputs": 1,
				"outputs": 1,
				"ef_components": validator.deterministic_experimental_frame_components(),
				"used_ai": used_ai,
				"duration": 5.0,
			}
			zf.writestr(
				validator.EF_METADATA_FILE,
				json.dumps(payload).encode("utf-8"),
			)

	return archive


def _new_tree():
	"""Show a native frame containing a LibraryTree."""
	frame = wx.Frame(None, title="Library tree Experimental Frame test", size=(420, 320))
	statusbar = frame.CreateStatusBar(3, wx.STB_SIZEGRIP)
	statusbar.SetStatusWidths([-2, -5, -1])
	frame.statusbar = statusbar
	tree = LibraryTree(
		frame,
		wx.ID_ANY,
		style=wx.TR_DEFAULT_STYLE
		| wx.TR_HIDE_ROOT
		| wx.TR_HAS_BUTTONS
		| wx.SUNKEN_BORDER,
	)
	sizer = wx.BoxSizer(wx.VERTICAL)
	sizer.Add(tree, 1, wx.EXPAND)
	frame.SetSizer(sizer)
	frame.Show()
	wx.GetApp().Yield(True)
	return frame, tree


def _visible_item_center(tree, item):
	"""Return the centre of the item's label in tree client coordinates."""
	tree.EnsureVisible(item)
	tree.ExpandAll()
	wx.GetApp().Yield(True)
	rect = tree.GetBoundingRect(item, True)
	assert rect.width > 0 and rect.height > 0, rect
	return wx.Point(rect.x + rect.width // 2, rect.y + rect.height // 2)


def test_library_helpers_read_and_build_experimental_frame():
	"""Stored metadata is validated and converted to an Experimental Frame."""
	work = tempfile.mkdtemp(prefix="library_ef_helpers_")

	try:
		archive = _make_atomic_archive(work, "LibraryEFModel", used_ai=True)
		metadata = read_library_experimental_frame(archive)
		assert metadata is not None
		assert metadata["model_label"] == "LibraryEFModel"
		assert metadata["model_class"] == "LibraryEFModel"
		assert metadata["used_ai"] is True

		hover = experimental_frame_hover_text(metadata)
		assert "Experimental Frame: stored (AI-generated)" in hover
		assert "duration 5 s" in hover
		assert "Generator, Acceptor, Transducer" in hover

		structure = build_library_experimental_frame(archive)
		assert structure is not None
		labels = [submodel.get("label") for submodel in structure["submodels"]]
		assert "LibraryEFModel" in labels
		assert all(name in labels for name in validator.EF_COMPONENT_NAMES)
		assert structure["connections"]

		plain = _make_atomic_archive(work, "PlainModel", with_ef=False)
		assert read_library_experimental_frame(plain) is None
		assert build_library_experimental_frame(plain) is None
	finally:
		shutil.rmtree(work, ignore_errors=True)


def test_library_tree_hover_and_left_click_show_experimental_frame():
	"""The hover tooltip and left click expose the stored Experimental Frame."""
	work = tempfile.mkdtemp(prefix="library_ef_gui_")
	archive = _make_atomic_archive(work, "LibraryEFModel")
	_make_atomic_archive(work, "PlainModel", with_ef=False)
	frame, tree = _new_tree()

	try:
		item, error = tree.AddComponent("LibraryEFModel.amd", work, tree.root)
		assert error is False
		plain_item, plain_error = tree.AddComponent("PlainModel.amd", work, tree.root)
		assert plain_error is False

		### Atomic models with a stored Experimental Frame get a distinct icon.
		item_image = tree.GetItemImage(item, wx.TreeItemIcon_Normal)
		assert item_image != tree.atomicidx
		assert item_image == tree._ef_icon_indices.get(tree.atomicidx)
		assert tree.GetItemImage(plain_item, wx.TreeItemIcon_Normal) == tree.atomicidx

		### Hovering an atomic model includes its Experimental Frame details.
		position = _visible_item_center(tree, item)
		motion = wx.MouseEvent(wx.wxEVT_MOTION)
		motion.SetPosition(position)
		tree.OnMotion(motion)
		tooltip = tree.GetToolTipText()
		assert "Atomic model: LibraryEFModel" in tooltip, tooltip
		assert "Experimental Frame: stored (deterministic)" in tooltip, tooltip
		assert "Generator, Acceptor, Transducer" in tooltip, tooltip
		assert "Left-click to view the Experimental Frame." in tooltip, tooltip

		### Left-clicking the model opens the stored Experimental Frame.
		down = wx.MouseEvent(wx.wxEVT_LEFT_DOWN)
		down.SetPosition(position)
		tree.OnLeftClick(down)
		up = wx.MouseEvent(wx.wxEVT_LEFT_UP)
		up.SetPosition(position)
		tree.OnLeftUp(up)
		wx.GetApp().Yield(True)

		preview = tree.experimental_frame_preview
		assert isinstance(preview, ExperimentalFramePreviewFrame), preview
		assert preview.IsShown()
		assert preview.GetTitle() == "Experimental Frame - LibraryEFModel"
		summary = preview.GetSummary()
		assert "Model: LibraryEFModel" in summary, summary
		assert "Experimental Frame: stored (deterministic)" in summary, summary
		assert "EF components: Generator, Acceptor, Transducer" in summary, summary
		assert "Ports: 1 input(s), 1 output(s)" in summary, summary
		layout = preview.preview_panel.GetLayout()
		assert layout is not None and len(layout["boxes"]) == 4, layout

		### Dragging a model box moves it together with its connections.
		panel = preview.preview_panel
		target = next(
			item for item in layout["boxes"] if item["label"] == "Generator"
		)
		old_x, old_y = target["x"], target["y"]
		start = wx.Point(int(old_x + 10), int(old_y + 10))

		class DragEvent:
			def __init__(self, point):
				self.point = point

			def GetPosition(self):
				return self.point

			def GetX(self):
				return self.point.x

			def GetY(self):
				return self.point.y

			def LeftIsDown(self):
				return True

			def Skip(self):
				pass

		panel.OnLeftDown(DragEvent(start))
		panel.OnMotion(DragEvent(wx.Point(start.x + 30, start.y + 20)))
		panel.OnLeftUp(DragEvent(wx.Point(start.x + 30, start.y + 20)))
		wx.GetApp().Yield(True)
		assert target["x"] == old_x + 30, (target["x"], old_x)
		assert target["y"] == old_y + 20, (target["y"], old_y)
		assert target["outputs"][0]["x"] == target["x"] + target["width"]

		### A second click reuses the existing preview window.
		again = tree.HandleExperimentalFrameClick(item, archive)
		assert again is preview

		### A model without metadata does not open a frame and closes the preview.
		plain_position = _visible_item_center(tree, plain_item)
		down.SetPosition(plain_position)
		tree.OnLeftClick(down)
		up.SetPosition(plain_position)
		tree.OnLeftUp(up)
		assert tree.experimental_frame_preview is None
		assert "No Experimental Frame stored in PlainModel.amd." in frame.statusbar.GetStatusText(0)
	finally:
		tree.CloseExperimentalFramePreview()
		frame.Destroy()
		shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
	test_library_helpers_read_and_build_experimental_frame()
	test_library_tree_hover_and_left_click_show_experimental_frame()

	print("\nAll library tree Experimental Frame tests passed!")
