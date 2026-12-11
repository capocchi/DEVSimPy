# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# test_trace_analyst.py --- Button, capture and window of the trace analyst.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/10/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

"""GUI test: the trace analyst collects the trace and opens its chat window.

Usage:
    python test_trace_analyst.py --autoclose
"""

import os
import shutil
import sys
import tempfile
import time

PLUGIN_DIR = os.path.join(
	os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
	"devsimpy",
	"plugins",
)

if PLUGIN_DIR not in sys.path:
	sys.path.insert(0, PLUGIN_DIR)

### the plug-in must not read (nor write) the settings of the user
CONFIG_DIR = tempfile.mkdtemp(prefix="trace_analyst_test_")
os.environ["TRACE_ANALYST_CONFIG"] = os.path.join(CONFIG_DIR, "trace_analyst.cfg")

### ApplicationController appends devsimpy/ to sys.path and updates builtins
from ApplicationController import TestApp

import wx

import trace_analyst
from PluginManager import PluginManager
from SimulationGUI import SimulationDialog

EXAMPLE = os.path.join(
	os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
	"examples",
	"model0",
	"model0.dsp",
)


class FakeBlock:
	"""Minimal block model (the label is used by the trace)."""

	label = "Generator"


class FakeModel:
	"""Minimal DEVS model seen by the SIM_VERBOSE handler."""

	myID = "g1"
	timeLast = 1.0
	myTimeAdvance = 2.0
	state = "active"
	IPorts = ("IN1",)
	OPorts = ("OUT1",)

	def __init__(self):
		self.myOutput = {"OUT1": 1}

	def getBlockModel(self):
		return FakeBlock()

	def peek(self, port):
		return 2


def sizer_contains(sizer, window):
	"""Return True when ``window`` is managed by ``sizer`` or one of its children."""
	if sizer is None:
		return False

	for item in sizer.GetChildren():
		if item.GetWindow() is window:
			return True

		if sizer_contains(item.GetSizer(), window):
			return True

	return False


def make_simulation_dialog():
	"""Create a simulation manager without showing it."""
	return SimulationDialog(wx.Frame(None), wx.NewIdRef(), "Trace analyst test")


def wait_for(predicate, timeout=5.0):
	"""Wait until ``predicate`` returns True (the collector is a thread)."""
	deadline = time.time() + timeout

	while time.time() < deadline:
		if predicate():
			return True

		time.sleep(0.02)

	return predicate()


class TraceAnalystTestFrame(wx.Frame):
	"""Run the checks of the plug-in and close the test application."""

	def __init__(self):
		wx.Frame.__init__(self, None, wx.NewIdRef(), "Trace analyst test")

		self.failures = []
		wx.CallAfter(self.run_checks)

	def check(self, label, condition):
		if not condition:
			self.failures.append(label)
			sys.stdout.write(f"FAILED: {label}\n")

	def run_checks(self):
		try:
			self.check_button_is_added_when_enabled()
			self.check_button_is_missing_when_disabled()
			self.check_capture()
			self.check_kernel_capture()
			self.check_chat_window()
			self.check_settings_dialog()

			if self.failures:
				sys.stdout.write(f"TRACE ANALYST: {len(self.failures)} check(s) failed\n")
			else:
				sys.stdout.write("TRACE ANALYST: all checks passed\n")
		finally:
			shutil.rmtree(CONFIG_DIR, ignore_errors=True)
			wx.CallAfter(self.Close)

	def check_button_is_added_when_enabled(self):
		if trace_analyst.PLUGIN_NAME in PluginManager.disabled_plugin:
			PluginManager.disabled_plugin.remove(trace_analyst.PLUGIN_NAME)

		dialog = make_simulation_dialog()

		try:
			button = getattr(dialog, "_trace_analyst_button", None)

			self.check("button added when enabled", button is not None)

			if button is None:
				return

			self.check("button belongs to the dialog panel", button.GetParent() is dialog.panel)
			self.check(
				"button is laid out",
				sizer_contains(dialog.panel.GetSizer(), button),
			)
			self.check(
				"button label",
				button.GetLabel() == trace_analyst.BUTTON_LABEL,
			)
		finally:
			### the status bar is created with wx.CallAfter: destroy after it
			wx.CallAfter(dialog.Destroy)

	def check_button_is_missing_when_disabled(self):
		PluginManager.disabled_plugin.append(trace_analyst.PLUGIN_NAME)

		try:
			dialog = make_simulation_dialog()
		finally:
			PluginManager.disabled_plugin.remove(trace_analyst.PLUGIN_NAME)

		try:
			self.check(
				"button not added when disabled",
				getattr(dialog, "_trace_analyst_button", None) is None,
			)
		finally:
			wx.CallAfter(dialog.Destroy)

	def check_capture(self):
		collector = trace_analyst._COLLECTOR
		thread = getattr(collector, "_thread", None)

		self.check(
			"collector thread alive",
			thread is not None and thread.is_alive(),
		)
		self.check("capture armed", wait_for(lambda: collector.enabled))

		### the capture must not depend on the 'verbose' plug-in: its event is
		### disabled here, so no other handler receives SIM_VERBOSE
		disabled = "SIM_VERBOSE" in PluginManager.disabled_event

		if not disabled:
			PluginManager.disabled_event.append("SIM_VERBOSE")

		try:
			### clear twice: the collector thread may still be processing the
			### event it took before the queue was drained
			collector.clear()
			time.sleep(0.3)
			collector.clear()
			self.check(
				"trace cleared",
				collector.event_total() == 0 and collector._events.qsize() == 0,
			)

			PluginManager.trigger_event("SIM_VERBOSE", clock=0.0)
			PluginManager.trigger_event("SIM_VERBOSE", model=FakeModel(), msg=1)
			PluginManager.trigger_event("SIM_VERBOSE", model=FakeModel(), msg=0)
			PluginManager.trigger_event("SIM_VERBOSE", model=FakeModel(), msg=1)
			PluginManager.trigger_event("SIM_VERBOSE", clock=4.0)

			captured = wait_for(lambda: collector.event_total() == 3)
			self.check("events captured", captured)

			summary = collector.summary_text()
			self.check("model listed in summary", "Generator" in summary)
			self.check(
				"external transitions counted",
				"EXTERNAL TRANSITION: 2" in summary,
			)
			self.check(
				"internal transitions counted",
				"INTERNAL TRANSITION: 1" in summary,
			)
			self.check("clock counted", "clock events         : 2" in summary)

			excerpt = collector.trace_excerpt(100000)
			self.check(
				"external block in excerpt",
				"\n\tEXTERNAL TRANSITION: Generator (g1)\n" in excerpt,
			)
			self.check("state in excerpt", "\t  New State: active\n" in excerpt)
			self.check("input ports in excerpt", "\t  Input Port Configuration:\n" in excerpt)
			self.check("input port value", "\t    IN1: 2\n" in excerpt)
			self.check(
				"output ports in excerpt",
				"\t  Output Port Configuration:\n\t    OUT1: 1\n" in excerpt,
			)
			self.check("clock line in excerpt", "CLOCK : 0.000000 \n" in excerpt)
		finally:
			if not disabled:
				PluginManager.disabled_event.remove("SIM_VERBOSE")

			collector.clear()

	def check_kernel_capture(self):
		"""Run a real PyDEVS model and check that its trace is captured."""
		import Container
		from DEVSKernel.PyDEVS.simulator import Sender

		collector = trace_analyst._COLLECTOR

		self.check("kernel: capture armed", wait_for(lambda: collector.enabled))

		diagram = Container.Diagram()
		result = diagram.LoadFile(EXAMPLE)

		if isinstance(result, Exception):
			self.check(f"kernel: example loaded ({result})", False)
			return

		master = Container.Diagram.makeDEVSInstance(diagram)

		if not master or isinstance(master, str):
			self.check("kernel: model built", False)
			return

		self.check("kernel: model built", True)

		### the other handlers of SIM_VERBOSE expect the verbose window
		disabled = "SIM_VERBOSE" in PluginManager.disabled_event

		if not disabled:
			PluginManager.disabled_event.append("SIM_VERBOSE")

		try:
			### building the model may already have emitted events
			time.sleep(0.3)
			collector.clear()
			errors_before = collector._errors

			Sender.send(master, (0, [], 0))

			for _step in range(60):
				clock = master.myTimeAdvance

				if clock == float("inf"):
					break

				Sender.send(master, (1, {}, clock))

			self.check(
				"kernel: events captured",
				wait_for(lambda: collector.event_total() > 0, timeout=10.0),
			)

			summary = collector.summary_text()
			excerpt = collector.trace_excerpt(100000)

			self.check(
				"kernel: transitions in excerpt",
				"EXTERNAL TRANSITION" in excerpt or "INTERNAL TRANSITION" in excerpt,
			)
			self.check(
				"kernel: block headers",
				"New State:" in excerpt
				and (
					"Input Port Configuration:" in excerpt
					or "Output Port Configuration:" in excerpt
				),
			)
			self.check(
				"kernel: statistics of a real model",
				"EXTERNAL TRANSITION" in summary and "INTERNAL TRANSITION" in summary,
			)
			self.check(
				"kernel: event clock range",
				"event clock range" in summary,
			)
			self.check(
				"kernel: no capture error",
				collector._errors == errors_before,
			)
		finally:
			if not disabled:
				PluginManager.disabled_event.remove("SIM_VERBOSE")

			collector.clear()

	def check_chat_window(self):
		dialog = trace_analyst.open_trace_analyst_dialog(self)

		try:
			self.check("chat window opened", dialog is not None)
			self.check("collected trace shown", bool(dialog.summary_text.GetValue()))
			self.check(
				"provider shown",
				"AI provider" in dialog.provider_label.GetLabel(),
			)
			self.check("send button present", dialog.send_button.IsEnabled())
			self.check(
				"conversation history starts empty",
				dialog._messages == [],
			)
		finally:
			dialog.Close(True)

		self.check("chat window released", trace_analyst._DIALOG is None)

	def check_settings_dialog(self):
		config = trace_analyst.plugin_config()
		dialog = trace_analyst.TraceAnalystSettingsDialog(self, config)

		try:
			values = dialog.values()

			self.check(
				"settings: collection flag",
				values["collect"] == bool(config["collect"]),
			)
			self.check(
				"settings: trace blocks",
				values["max_records"] == int(config["max_records"]),
			)
			self.check(
				"settings: display switches",
				values["show_ext"] == bool(config["show_ext"])
				and values["show_int"] == bool(config["show_int"])
				and values["show_clock"] == bool(config["show_clock"])
				and values["show_coll"] == bool(config["show_coll"]),
			)
			self.check(
				"settings: trace file",
				values["trace_file"] == str(config.get("trace_file", "")),
			)
		finally:
			dialog.Destroy()


if __name__ == "__main__":
	app = TestApp(0)
	frame = TraceAnalystTestFrame()
	app.RunTest(frame)
