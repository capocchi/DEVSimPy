# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# test_simulationsnapshot_restore.py --- End-to-end snapshot restore tests.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/03/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

"""Integration tests for the PyDEVS resume path.

The tests load ``examples/model0/model0.dsp``, initialize the model by hand
(no GUI, no thread), capture a snapshot and check that both the ``original``
and ``bag-based`` strategies resume at the saved clock instead of restarting
at ``t = 0``.

Run with:
    python tests/test_simulationsnapshot_restore.py
"""

import builtins
import os
import sys

### Paths ---------------------------------------------------------------
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(TESTS_DIR)
PACKAGE_DIR = os.path.join(ROOT_DIR, "devsimpy")

if PACKAGE_DIR not in sys.path:
	sys.path.insert(0, PACKAGE_DIR)

### the simulation must run without wxPython
from config import GLOBAL_SETTINGS, USER_SETTINGS

GLOBAL_SETTINGS["GUI_FLAG"] = False
GLOBAL_SETTINGS["INFINITY"] = float("inf")
builtins.__dict__.update(GLOBAL_SETTINGS)
builtins.__dict__.update(USER_SETTINGS)

import Container

import SimulationSnapshot as ss
from DEVSKernel.PyDEVS.SimStrategies import (
	BagBasedPyDEVSSimStrategy,
	OriginalPyDEVSSimStrategy,
)
from DEVSKernel.PyDEVS.simulator import Sender

EXAMPLE = os.path.join(ROOT_DIR, "examples", "model0", "model0.dsp")


### Helpers -------------------------------------------------------------
def build_master():
	"""Load the example diagram and return ``(diagram, master)``."""

	diagram = Container.Diagram()
	result = diagram.LoadFile(EXAMPLE)
	assert not isinstance(result, Exception), result
	master = Container.Diagram.makeDEVSInstance(diagram)
	assert master and not isinstance(master, str), master
	master.FINAL_TIME = 100.0
	return diagram, master


def initialized_master_with_snapshot():
	"""Return ``(master, snapshot)`` captured at a consistent suspend point."""

	_, master = build_master()

	### initialize the root coordinator (t = 0)
	Sender.send(master, (0, [], 0))
	assert master.myTimeAdvance != float("inf"), "the example model has no event"

	### the example model emits a burst of zero-time events at t=0: advance
	### until the next event is strictly in the future so that a resume can be
	### distinguished from a restart at t=0
	for _ in range(50):
		clock = master.myTimeAdvance
		if clock == float("inf"):
			break
		Sender.send(master, (1, {}, clock))
		if master.myTimeAdvance > 0:
			break

	clock = master.myTimeAdvance
	assert clock != float("inf"), "the example model became passive"
	assert clock > 0, f"unexpected next event time: {clock}"

	snapshot = ss.capture_snapshot(
		master,
		clock=clock,
		kernel="PyDEVS",
		settings={"strategy": "bag-based", "final_time": 100.0},
	)
	assert snapshot["mode"] == "exact"
	return master, snapshot


class DummySimulator:
	"""Minimal simulator interface expected by the PyDEVS strategies."""

	def __init__(self, master, snapshot):
		self.model = master
		self.snapshot = snapshot
		self.end_flag = False
		self.thread_suspend = False
		self.thread_sleep = False
		self._sleeptime = 0.0
		self.ntl = False
		self.cpu_time = -1
		self.sent = []

	def getMaster(self):
		return self.model

	def send(self, devs, msg):
		self.sent.append(msg)
		return Sender.send(devs, msg)

	def terminate(self, error=False, msg=None):
		self.end_flag = True

	def _on_suspend_point(self, clock=None):
		pass


### Tests ---------------------------------------------------------------
def test_capture_is_exact():
	_, snapshot = initialized_master_with_snapshot()
	assert snapshot["mode"] == "exact"
	assert snapshot["clock"] > 0
	assert snapshot["kernel"] == "PyDEVS"
	assert len(snapshot["models"]) >= 3
	print("OK test_capture_is_exact")


def test_bag_based_resume_starts_at_snapshot_clock():
	_, snapshot = initialized_master_with_snapshot()
	_, master = build_master()

	simulator = DummySimulator(master, snapshot)
	strategy = BagBasedPyDEVSSimStrategy(simulator=simulator)
	strategy.simulate(T=snapshot["clock"])

	assert simulator.sent, "the resumed strategy sent no message"
	kind, _payload, time_sent = simulator.sent[0]
	assert kind == 1, "a resumed simulation must not re-send the init message"
	assert time_sent == snapshot["clock"], (time_sent, snapshot["clock"])

	print("OK test_bag_based_resume_starts_at_snapshot_clock")


def test_original_resume_starts_at_snapshot_clock():
	_, snapshot = initialized_master_with_snapshot()
	_, master = build_master()

	simulator = DummySimulator(master, snapshot)
	strategy = OriginalPyDEVSSimStrategy(simulator=simulator)
	strategy.simulate(T=snapshot["clock"])

	assert simulator.sent, "the resumed strategy sent no message"
	kind, _children, time_sent = simulator.sent[0]
	assert kind == 1, "a resumed simulation must not re-send the init message"
	assert time_sent == snapshot["clock"], (time_sent, snapshot["clock"])

	print("OK test_original_resume_starts_at_snapshot_clock")


def test_replay_snapshot_restarts_from_zero():
	_, snapshot = initialized_master_with_snapshot()
	snapshot["mode"] = "replay"
	snapshot["models"] = {}
	_, master = build_master()

	simulator = DummySimulator(master, snapshot)
	strategy = BagBasedPyDEVSSimStrategy(simulator=simulator)
	strategy.simulate(T=1.0)

	assert simulator.sent, "the strategy sent no message"
	kind, _payload, time_sent = simulator.sent[0]
	assert kind == 0, "a replay snapshot must re-initialize the model at t=0"
	assert time_sent == 0

	print("OK test_replay_snapshot_restarts_from_zero")


if __name__ == "__main__":
	print("Running Simulation Snapshot restore tests...\n")

	test_capture_is_exact()
	test_bag_based_resume_starts_at_snapshot_clock()
	test_original_resume_starts_at_snapshot_clock()
	test_replay_snapshot_restarts_from_zero()

	print("\nAll tests passed!")
