# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# test_coupledstructuregui.py --- Build a coupled model from a structure.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/11/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

"""GUI test: apply an AI coupled structure to a real ``ContainerBlock``.

Usage:
    python test_coupledstructuregui.py --autoclose
"""

import os
import pickle
import shutil
import sys
import tempfile
import zipfile

PLUGIN_DIR = os.path.join(
	os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
	"devsimpy",
	"plugins",
)
if PLUGIN_DIR not in sys.path:
	sys.path.insert(0, PLUGIN_DIR)

### ApplicationController appends devsimpy/ to sys.path and updates builtins
from ApplicationController import TestApp

import wx
import Container  # type: ignore
import CoupledStructure as cs
import Menu
import ses_generator

MODEL_TEMPLATE = '''# -*- coding: utf-8 -*-

from DomainInterface import DomainBehavior


class {name}(DomainBehavior):
	"""Minimal atomic model used by the coupled structure test."""

	def __init__(self):
		DomainBehavior.__init__(self)
'''


def write_model(directory, name):
	"""Create a minimal atomic model and return its python path."""
	path = os.path.join(directory, f"{name}.py")
	with open(path, "w", encoding="utf-8") as stream:
		stream.write(MODEL_TEMPLATE.format(name=name))
	return path


def make_container(label, inputs=1, outputs=1):
	"""Create a ContainerBlock with its graphical input/output ports."""
	block = Container.ContainerBlock(label, inputs, outputs)

	for index in range(inputs):
		port = Container.iPort(label=f"IPort {index}")
		port.id = index
		block.AddShape(port)

	for index in range(outputs):
		port = Container.oPort(label=f"OPort {index}")
		port.id = index
		block.AddShape(port)

	return block


def structure_for(catalog):
	return cs.normalize_coupled_structure(
		{
			"name": "CoupledAI",
			"description": "source and sink",
			"inputs": 1,
			"outputs": 1,
			"submodels": [
				{"label": "Src", "model": "AiSource", "inputs": 0, "outputs": 1},
				{"label": "Snk", "model": "AiSink", "inputs": 1, "outputs": 1},
			],
			"connections": [
				{"source": "__input__", "source_port": 0, "target": "Snk", "target_port": 0},
				{"source": "Src", "source_port": 0, "target": "Snk", "target_port": 0},
				{"source": "Snk", "source_port": 0, "target": "__output__", "target_port": 0},
			],
		},
		catalog=catalog,
	)


def generated_structure():
	"""Structure whose submodels must be generated on disk."""
	return cs.normalize_coupled_structure(
		{
			"name": "GeneratedAI",
			"description": "generated source and stub sink",
			"inputs": 0,
			"outputs": 1,
			"submodels": [
				{
					"label": "Gen",
					"generate": "behavior",
					"behavior": "emits a message every second",
					"inputs": 0,
					"outputs": 1,
				},
				{"label": "Sink", "generate": "stub", "inputs": 1, "outputs": 0},
			],
			"connections": [
				{"source": "Gen", "source_port": 0, "target": "Sink", "target_port": 0},
			],
		},
		catalog=[],
	)


def run_checks():
	"""Exercise apply_coupled_structure and return the collected results."""
	results = []

	def check(name, condition, extra=None):
		results.append((name, bool(condition), extra))
		return bool(condition)

	temp_dir = tempfile.mkdtemp()

	try:
		source_py = write_model(temp_dir, "AiSource")
		sink_py = write_model(temp_dir, "AiSink")

		catalog = [
			{
				"name": "AiSource",
				"model": "AiSource",
				"kind": "atomic",
				"python_path": source_py,
				"archive": "",
				"inputs": 0,
				"outputs": 1,
			},
			{
				"name": "AiSink",
				"model": "AiSink",
				"kind": "atomic",
				"python_path": sink_py,
				"archive": "",
				"inputs": 1,
				"outputs": 1,
			},
		]

		structure = structure_for(catalog)
		block = make_container("CoupledAI", 1, 1)

		counts = cs.apply_coupled_structure(block, structure)
		check("apply returns counts", counts == (2, 3), counts)

		shapes = list(block.GetShapeList())
		blocks = [shape for shape in shapes if isinstance(shape, Container.Block)]
		connections = [
			shape for shape in shapes if isinstance(shape, Container.ConnectionShape)
		]

		check("two submodels", len(blocks) == 2, len(blocks))
		check("three connections", len(connections) == 3, len(connections))
		check("ports are preserved", len(shapes) - len(blocks) - len(connections) == 2)

		labels = {b.label for b in blocks}
		check("submodel labels", labels == {"Src", "Snk"}, labels)

		label_block = Container.Block("inToken_Generator")
		dc = wx.MemoryDC()
		dc.SelectObject(wx.Bitmap(200, 150))
		label_block.draw(dc)
		label_width, _ = dc.GetTextExtent(label_block.label)
		check(
			"long generated label fits its block",
			label_width <= label_block.x[1] - label_block.x[0] - 25,
			(label_width, label_block.x[1] - label_block.x[0]),
		)
		dc.SelectObject(wx.NullBitmap)

		menu_block = Container.ContainerBlock("WithSES")
		menu_block.model_path = ""
		menu_block.ses_payload = {"ses": {"name": "WithSES"}}

		class MenuCanvas:
			def __init__(self):
				self.bindings = {}

			def GetDiagram(self):
				return self

			def GetShapeList(self):
				return []

			def Bind(self, event_type, handler, id=None):
				self.bindings[id] = handler

			def __getattr__(self, name):
				return lambda *args, **kwargs: None

		class MenuEvent:
			def __init__(self, event_canvas):
				self.event_canvas = event_canvas

			def GetEventObject(self):
				return self.event_canvas

		menu_canvas = MenuCanvas()
		menu = Menu.ShapePopupMenu(menu_block, MenuEvent(menu_canvas))
		was_disabled = ses_generator.PLUGIN_NAME in ses_generator.PluginManager.disabled_plugin
		if was_disabled:
			ses_generator.PluginManager.disabled_plugin.remove(ses_generator.PLUGIN_NAME)
		try:
			ses_generator.add_ses_menu(menu, menu_block)
		finally:
			if was_disabled:
				ses_generator.PluginManager.disabled_plugin.append(ses_generator.PLUGIN_NAME)

		edit_items = [
			item for item in menu.GetMenuItems()
			if item.GetItemLabelText() == "Edit"
		]
		submenu_labels = [
			item.GetItemLabelText()
			for item in edit_items[0].GetSubMenu().GetMenuItems()
		] if edit_items else []
		check(
			"coupled Edit menu has Model and From SES choices",
			len(edit_items) == 1 and submenu_labels == ["Model", "From SES"],
			([item.GetItemLabelText() for item in menu.GetMenuItems()], submenu_labels),
		)
		model_item = edit_items[0].GetSubMenu().GetMenuItems()[0]
		check(
			"coupled Model choice opens model editor",
			menu_canvas.bindings.get(model_item.GetId()) == menu_block.OnEditor,
		)
		menu.Destroy()

		### a coupled model generated from the request alone has no SES yet:
		### its archive keeps the request and the structure, and the Edit
		### submenu must still reopen the SES Generator
		request_block = Container.ContainerBlock("NoSES")
		request_block.model_path = ""
		request_block.ses_payload = {
			"version": ses_generator.SES_PAYLOAD_VERSION,
			"ses": None,
			"prompt": "Build a line",
			"structure": {"name": "NoSES", "submodels": []},
		}

		if was_disabled and ses_generator.PLUGIN_NAME in (
			ses_generator.PluginManager.disabled_plugin
		):
			ses_generator.PluginManager.disabled_plugin.remove(ses_generator.PLUGIN_NAME)

		request_menu = Menu.ShapePopupMenu(request_block, MenuEvent(MenuCanvas()))
		try:
			ses_generator.add_ses_menu(request_menu, request_block)
		finally:
			if was_disabled:
				ses_generator.PluginManager.disabled_plugin.append(
					ses_generator.PLUGIN_NAME
				)

		request_edit = next(
			(
				item
				for item in request_menu.GetMenuItems()
				if item.GetItemLabelText() == "Edit"
			),
			None,
		)
		request_labels = (
			[item.GetItemLabelText() for item in request_edit.GetSubMenu().GetMenuItems()]
			if request_edit is not None
			else []
		)
		check(
			"coupled model without SES still offers the SES Generator",
			request_labels == ["Model", ses_generator.MENU_LABEL],
			request_labels,
		)
		request_menu.Destroy()

		input_port = next(s for s in shapes if isinstance(s, Container.iPort))
		output_port = next(s for s in shapes if isinstance(s, Container.oPort))

		external_input = [
			c
			for c in connections
			if c.input and c.input[0] is input_port and c.output and c.output[0].label == "Snk"
		]
		check("external input coupling", len(external_input) == 1, len(external_input))

		internal = [
			c
			for c in connections
			if c.input and c.input[0].label == "Src" and c.output and c.output[0].label == "Snk"
		]
		check("internal coupling", len(internal) == 1, len(internal))

		external_output = [
			c
			for c in connections
			if c.input and c.input[0].label == "Snk" and c.output and c.output[0] is output_port
		]
		check("external output coupling", len(external_output) == 1, len(external_output))

		### applying twice must not duplicate the diagram content
		cs.apply_coupled_structure(block, structure)
		shapes = list(block.GetShapeList())
		blocks = [shape for shape in shapes if isinstance(shape, Container.Block)]
		connections = [
			shape for shape in shapes if isinstance(shape, Container.ConnectionShape)
		]

		check("idempotent submodels", len(blocks) == 2, len(blocks))
		check("idempotent connections", len(connections) == 3, len(connections))
		check("idempotent ports", len(shapes) == 7, len(shapes))

		### a container without enough input port shapes must be rejected
		small = Container.ContainerBlock("Small", 0, 1)
		try:
			cs.apply_coupled_structure(small, structure)
		except cs.CoupledStructureError:
			check("missing input port rejected", True)
		else:
			check("missing input port rejected", False)

		### generated submodels are written next to the coupled model
		generated = generated_structure()
		generated_block = make_container("GeneratedAI", 0, 1)
		generated_block.model_path = os.path.join(temp_dir, "GeneratedAI.cmd")

		counts = cs.apply_coupled_structure(generated_block, generated)
		check("generated apply counts", counts == (2, 1), counts)

		gen_archive = os.path.join(temp_dir, "GeneratedAI_Gen.amd")
		sink_archive = os.path.join(temp_dir, "GeneratedAI_Sink.amd")

		check("generated Gen archive", os.path.exists(gen_archive))
		check("generated Sink archive", os.path.exists(sink_archive))

		with zipfile.ZipFile(gen_archive) as archive:
			names = archive.namelist()
			code = archive.read("GeneratedAI_Gen.py").decode("utf-8")
			dat = archive.read("DEVSimPyModel.dat")

		check(
			"generated archive entries",
			"GeneratedAI_Gen.py" in names and "DEVSimPyModel.dat" in names,
			names,
		)
		check(
			"generated code class",
			"class Gen(DomainBehavior)" in code,
		)

		try:
			pickle.loads(dat)
		except Exception as error:
			check("generated dat is a pickle", False, error)
		else:
			check("generated dat is a pickle", True)

		generated_blocks = [
			shape
			for shape in generated_block.GetShapeList()
			if isinstance(shape, Container.Block)
		]
		check(
			"generated submodel labels",
			{block.label for block in generated_blocks} == {"Gen", "Sink"},
			{block.label for block in generated_blocks},
		)

		### the generated archive must be loadable as a normal library model
		import Components

		loaded = Components.AMDComponent.Load(gen_archive, "Gen")
		check(
			"generated archive loads",
			loaded is not None and loaded.label == "Gen",
			getattr(loaded, "label", None),
		)

		generated_class = Components.GetClass(loaded.python_path)
		try:
			generated_class()
		except Exception as error:
			check("generated model instantiates", False, error)
		else:
			check("generated model instantiates", True)

		copy_source_archive = os.path.join(
			temp_dir,
			"CopyCoupled_QueueCopy.amd",
		)
		copy_source_code = cs.stub_atomic_code("ExistingQueue", 1, 1)
		with zipfile.ZipFile(copy_source_archive, "w") as archive:
			archive.writestr("ExistingQueue.py", copy_source_code)
			archive.writestr("queue_config.json", '{"capacity": 10}')
			archive.writestr("DEVSimPyModel.dat", "source diagram")

		copy_catalog = [
			{
				"name": "ExistingQueue",
				"model": "ExistingQueue",
				"kind": "atomic",
				"python_path": os.path.join(
					copy_source_archive,
					"ExistingQueue.py",
				),
				"archive": copy_source_archive,
				"inputs": 1,
				"outputs": 1,
			}
		]
		copy_code = cs.stub_atomic_code("QueueCopy", 1, 1)
		copy_structure = cs.normalize_coupled_structure(
			{
				"name": "CopyCoupled",
				"inputs": 0,
				"outputs": 0,
				"submodels": [
					{
						"label": "QueueCopy",
						"generate": "copy",
						"model": "ExistingQueue",
						"behavior": "orders items by priority",
						"code": copy_code,
					}
				],
				"connections": [],
			},
			catalog=copy_catalog,
		)
		copy_block = make_container("CopyCoupled", 0, 0)
		copy_block.model_path = os.path.join(temp_dir, "CopyCoupled.cmd")

		copy_counts = cs.apply_coupled_structure(copy_block, copy_structure)
		copy_archive = os.path.join(
			temp_dir,
			"CopyCoupled_QueueCopy_copy.amd",
		)
		check("copy submodel apply counts", copy_counts == (1, 0), copy_counts)
		check("library source archive preserved", os.path.exists(copy_source_archive))
		check("copy submodel archive created", os.path.exists(copy_archive))

		with zipfile.ZipFile(copy_source_archive) as source_archive:
			check(
				"library source code preserved",
				source_archive.read("ExistingQueue.py").decode("utf-8")
				== copy_source_code,
			)

		with zipfile.ZipFile(copy_archive) as copied_archive:
			copy_names = copied_archive.namelist()
			copy_model_code = copied_archive.read(
				"CopyCoupled_QueueCopy_copy.py"
			).decode("utf-8")
			check(
				"copy retains library assets",
				copied_archive.read("queue_config.json") == b'{"capacity": 10}',
			)
			check(
				"copy contains adapted model code",
				"class QueueCopy(DomainBehavior)" in copy_model_code,
			)
			check(
				"copy archive has its own diagram data",
				"DEVSimPyModel.dat" in copy_names
				and copied_archive.read("DEVSimPyModel.dat")
				!= b"source diagram",
			)

		### an existing atomic archive can be reused by value
		reuse_structure = cs.normalize_coupled_structure(
			{
				"name": "ReuseExisting",
				"inputs": 0,
				"outputs": 0,
				"submodels": [
					{
						"label": "QueueReuse",
						"model": "ExistingQueue",
						"inputs": 1,
						"outputs": 1,
					}
				],
				"connections": [],
			},
			catalog=copy_catalog,
		)
		reuse_block = make_container("ReuseExisting", 0, 0)
		reuse_block.model_path = os.path.join(temp_dir, "ReuseExisting.cmd")

		reuse_counts = cs.apply_coupled_structure(
			reuse_block,
			reuse_structure,
			copy_existing=True,
		)
		reuse_archive = os.path.join(temp_dir, "ReuseExisting_QueueReuse.amd")

		check("existing archive copied", os.path.isfile(reuse_archive))
		check(
			"existing archive apply counts",
			reuse_counts == (1, 0),
			reuse_counts,
		)
		check(
			"existing archive source preserved",
			os.path.exists(copy_source_archive),
		)
		check(
			"existing archive copied submodel",
			reuse_structure["submodels"][0]["archive"] == reuse_archive,
		)

		### an existing library model can be copied next to the coupled model
		copied_structure = structure_for(catalog)
		copied_block = make_container("CopyExistingAI", 1, 1)
		copied_block.model_path = os.path.join(temp_dir, "CopyExistingAI.cmd")

		copied_counts = cs.apply_coupled_structure(
			copied_block,
			copied_structure,
			copy_existing=True,
		)
		copied_source = os.path.join(temp_dir, "CopyExistingAI_Src.py")
		copied_sink = os.path.join(temp_dir, "CopyExistingAI_Snk.py")

		check(
			"existing models copied",
			os.path.isfile(copied_source) and os.path.isfile(copied_sink),
		)
		check(
			"existing model copy apply counts",
			copied_counts == (2, 3),
			copied_counts,
		)
		check(
			"submodel points at its copy",
			copied_structure["submodels"][0]["python_path"] == copied_source,
		)
		check(
			"library models preserved",
			os.path.isfile(source_py) and os.path.isfile(sink_py),
		)

	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	return results


def main():
	import wx

	app = TestApp(0)
	top = wx.Frame(None)
	top.Hide()
	app.SetTopWindow(top)

	results = run_checks()

	failed = [result for result in results if not result[1]]
	for name, ok, extra in results:
		status = "OK" if ok else "FAIL"
		suffix = "" if extra is None else f" ({extra})"
		print(f"{status} {name}{suffix}")

	top.Destroy()

	if failed:
		print(f"\n{len(failed)} check(s) failed!")
		sys.exit(1)

	print("\nAll checks passed!")


if __name__ == "__main__":
	main()
