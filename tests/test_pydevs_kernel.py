# -*- coding: utf-8 -*- # noqa: UP009

"""Non-GUI unit tests for PyDEVS kernel optimizations.

Run with:
    python tests/test_pydevs_kernel.py
"""

import builtins
import os
import sys

### Paths ---------------------------------------------------------------
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(TESTS_DIR), "devsimpy")

if PACKAGE_DIR not in sys.path:
	sys.path.insert(0, PACKAGE_DIR)

### the tests must run without wxPython
from config import GLOBAL_SETTINGS, USER_SETTINGS

GLOBAL_SETTINGS["GUI_FLAG"] = False
GLOBAL_SETTINGS["INFINITY"] = float("inf")
builtins.__dict__.update(GLOBAL_SETTINGS)
builtins.__dict__.update(USER_SETTINGS)

import Patterns  # noqa: F401
from DEVSKernel.PyDEVS.DEVS import AtomicDEVS, CoupledDEVS, handler, transition
from DEVSKernel.PyDEVS.SimStrategies import BagBasedPyDEVSSimStrategy
from DEVSKernel.PyDEVS.simulator import Sender, resolve_handler, resolve_transition


class DummySimulator:
	"""Minimal simulator interface expected by PyDEVS strategies."""

	def __init__(self, master, ntl=False):
		self.model = master
		self.end_flag = False
		self.thread_suspend = False
		self.thread_sleep = False
		self._sleeptime = 0.0
		self.ntl = ntl
		self.cpu_time = 0.0

	def getMaster(self):
		return self.model

	def send(self, devs, msg):
		return Sender.send(devs, msg)

	def terminate(self, error=False, msg=None):
		self.end_flag = True

	def _on_suspend_point(self, clock=None):
		pass


class Decorated(AtomicDEVS):
	"""Atomic model using decorated hooks with non-legacy names."""

	def __init__(self):
		AtomicDEVS.__init__(self, "decorated")
		self.phase = 0
		self.out = self.addOutPort()
		self.inp = self.addInPort()

	@transition("internal")
	def a_internal(self):
		self.phase += 1

	@transition("external")
	def a_external(self):
		self.phase += 10

	@handler("output")
	def a_output(self):
		self.poke(self.out, self.phase)

	@handler("time_advance")
	def a_ta(self):
		return 2.0


class Legacy(AtomicDEVS):
	"""Atomic model using the legacy method names."""

	def __init__(self, name="legacy", phase=0):
		AtomicDEVS.__init__(self, name)
		self.phase = phase
		self.out = self.addOutPort()
		self.inp = self.addInPort()

	def intTransition(self):
		self.phase += 1

	def outputFnc(self):
		self.poke(self.out, self.phase)

	def timeAdvance(self):
		return 1.0


class Root(CoupledDEVS):
	pass


class Timed(AtomicDEVS):
	"""Atomic model with a fixed time advance recording internal transitions."""

	def __init__(self, name="timed", ta=1.0, log=None):
		AtomicDEVS.__init__(self, name)
		self.ta = ta
		self.count = 0
		self.log = log
		self.out = self.addOutPort()
		self.inp = self.addInPort()

	def intTransition(self):
		self.count += 1
		if self.log is not None:
			self.log.append(self.name)

	def timeAdvance(self):
		return self.ta


class CustomSelectRoot(CoupledDEVS):
	"""Coupled model overriding select and recording its imminent lists."""

	def __init__(self):
		CoupledDEVS.__init__(self, "custom-select")
		self.calls = []

	def select(self, immList):
		self.calls.append(list(immList))
		return immList[-1]


class ZeroDelay(AtomicDEVS):
	"""Atomic model firing once at its first time then once with zero delay."""

	def __init__(self):
		AtomicDEVS.__init__(self, "zero-delay")
		self.count = 0
		self.out = self.addOutPort()
		self.inp = self.addInPort()

	def intTransition(self):
		self.count += 1

	def timeAdvance(self):
		return 0.0 if self.count == 1 else 2.0


class ChangeTaOnInput(AtomicDEVS):
	"""Atomic model whose external input changes its next time advance."""

	def __init__(self, initial_ta, delayed_ta):
		AtomicDEVS.__init__(self, "change-ta")
		self.delay = initial_ta
		self.delayed_ta = delayed_ta
		self.received = 0
		self.internal = 0
		self.out = self.addOutPort()
		self.inp = self.addInPort()

	def extTransition(self):
		self.received += 1
		self.delay = self.delayed_ta

	def intTransition(self):
		self.internal += 1
		self.delay = 5.0

	def timeAdvance(self):
		return self.delay


class Source(AtomicDEVS):
	"""Periodic source emitting its internal counter."""

	def __init__(self, ta=1.0):
		AtomicDEVS.__init__(self, "source")
		self.ta = ta
		self.count = 0
		self.out = self.addOutPort()
		self.inp = self.addInPort()

	def outputFnc(self):
		self.poke(self.out, self.count)

	def intTransition(self):
		self.count += 1

	def timeAdvance(self):
		return self.ta


class Sink(AtomicDEVS):
	"""Passive sink becoming active for 10 time units on each input."""

	def __init__(self):
		AtomicDEVS.__init__(self, "sink")
		self.delay = builtins.INFINITY
		self.received = []
		self.out = self.addOutPort()
		self.inp = self.addInPort()

	def extTransition(self):
		self.received.append((self.elapsed, self.peek(self.inp)))
		self.delay = 10.0

	def timeAdvance(self):
		return self.delay


def assert_scheduler_consistent(model):
	"""Check the incremental scheduler matches a full rescan of *model*."""

	if not isinstance(model, CoupledDEVS):
		return
	children = model.componentSet
	for child in children:
		assert model._pydevs_times[child] == child.myTimeAdvance
		assert_scheduler_consistent(child)

	min_ta = min((child.myTimeAdvance for child in children), default=builtins.INFINITY)
	expected = {child for child in children if child.myTimeAdvance == min_ta}
	assert model._pydevs_min == min_ta, (model._pydevs_min, min_ta)
	assert model.myTimeAdvance == min_ta, (model.myTimeAdvance, min_ta)
	assert set(model.immChildren) == expected
	assert model._pydevs_imm_set == expected
	assert len(model.immChildren) == len(expected)
	for i, child in enumerate(model.immChildren):
		assert model._pydevs_imm_pos[child] == i


### Tests ---------------------------------------------------------------
def test_resolver_cache_returns_bound_methods_for_each_instance():
	first = Decorated()
	second = Decorated()

	assert resolve_transition(first, "internal").__func__ is Decorated.a_internal
	assert resolve_transition(first, "external").__func__ is Decorated.a_external
	assert resolve_handler(first, "output").__func__ is Decorated.a_output
	assert resolve_handler(first, "time_advance").__func__ is Decorated.a_ta
	assert resolve_transition(second, "internal").__self__ is second

	legacy = Legacy()
	assert resolve_transition(legacy, "internal").__func__ is Legacy.intTransition
	assert resolve_handler(legacy, "time_advance").__func__ is Legacy.timeAdvance
	print("OK test_resolver_cache_returns_bound_methods_for_each_instance")


def test_select_uses_priority_list_and_component_order():
	root = Root()
	first = Legacy("first")
	second = Legacy("second")
	root.addSubModel(first)
	root.addSubModel(second)

	root.PRIORITY_LIST = [second, first]
	assert root.select([first, second]) is second

	root.PRIORITY_LIST = []
	assert root.select([second, first]) is first
	assert root.select([first]) is first
	print("OK test_select_uses_priority_list_and_component_order")


def test_bag_based_simulation_handles_decorated_models():
	root = Root()
	root.addSubModel(Decorated())
	root.addSubModel(Decorated())
	simulator = DummySimulator(root)
	strategy = BagBasedPyDEVSSimStrategy(simulator)

	strategy.simulate(T=5.0)
	assert all(model.phase == 2 for model in root.componentSet)
	print("OK test_bag_based_simulation_handles_decorated_models")


def test_bag_based_ntl_stops_when_model_becomes_passive():
	class Once(AtomicDEVS):
		def __init__(self):
			AtomicDEVS.__init__(self, "once")
			self.count = 0
			self.out = self.addOutPort()
			self.inp = self.addInPort()

		def intTransition(self):
			self.count += 1

		def timeAdvance(self):
			return 1.0 if self.count == 0 else builtins.INFINITY

	root = Root()
	once = Once()
	root.addSubModel(once)
	simulator = DummySimulator(root, ntl=True)
	strategy = BagBasedPyDEVSSimStrategy(simulator)

	strategy.simulate(T=100.0)
	assert once.count == 1
	assert root.myTimeAdvance == builtins.INFINITY
	assert simulator.end_flag is True
	assert_scheduler_consistent(root)
	print("OK test_bag_based_ntl_stops_when_model_becomes_passive")


def test_incremental_scheduler_preserves_simultaneous_order_and_priority():
	log = []
	root = Root()
	first = Timed("first", 1.0, log)
	second = Timed("second", 1.0, log)
	third = Timed("third", 1.0, log)
	for model in (first, second, third):
		root.addSubModel(model)

	simulator = DummySimulator(root)
	BagBasedPyDEVSSimStrategy(simulator).simulate(T=1.0)
	assert log == ["first", "second", "third"]
	assert all(model.count == 1 for model in root.componentSet)
	assert_scheduler_consistent(root)

	log.clear()
	root = Root()
	first = Timed("first", 1.0, log)
	second = Timed("second", 1.0, log)
	third = Timed("third", 1.0, log)
	for model in (first, second, third):
		root.addSubModel(model)
	root.PRIORITY_LIST = [third, first, second]

	simulator = DummySimulator(root)
	BagBasedPyDEVSSimStrategy(simulator).simulate(T=1.0)
	assert log == ["third", "first", "second"]
	assert_scheduler_consistent(root)
	print("OK test_incremental_scheduler_preserves_simultaneous_order_and_priority")


def test_custom_select_receives_component_order():
	root = CustomSelectRoot()
	first = Timed("first", 1.0)
	second = Timed("second", 1.0)
	root.addSubModel(first)
	root.addSubModel(second)

	simulator = DummySimulator(root)
	BagBasedPyDEVSSimStrategy(simulator).simulate(T=1.0)
	assert root.calls == [[first, second], [first]]
	assert first.count == 1
	assert second.count == 1
	assert_scheduler_consistent(root)
	print("OK test_custom_select_receives_component_order")


def test_zero_delay_transition_stays_imminent():
	root = Root()
	model = ZeroDelay()
	root.addSubModel(model)
	simulator = DummySimulator(root)

	BagBasedPyDEVSSimStrategy(simulator).simulate(T=3.0)
	assert model.count == 2
	assert root.myTimeAdvance == 4.0
	assert_scheduler_consistent(root)
	print("OK test_zero_delay_transition_stays_imminent")


def test_external_transition_updates_scheduler_time_advance():
	root = Root()
	root_in = root.addInPort()
	sink = ChangeTaOnInput(10.0, 1.0)
	root.addSubModel(sink)
	root.connectPorts(root_in, sink.inp)

	Sender.send(root, (0, [], 0))
	assert root.myTimeAdvance == 10.0
	assert_scheduler_consistent(root)

	Sender.send(root, ({root_in: 1}, [], 2.0))
	assert sink.received == 1
	assert sink.myTimeAdvance == 3.0
	assert root.myTimeAdvance == 3.0
	assert root.immChildren == [sink]
	assert_scheduler_consistent(root)

	Sender.send(root, (1, {}, 3.0))
	assert sink.internal == 1
	assert sink.myTimeAdvance == 8.0
	assert root.myTimeAdvance == 8.0
	assert_scheduler_consistent(root)

	root = Root()
	root_in = root.addInPort()
	sink = ChangeTaOnInput(5.0, 10.0)
	root.addSubModel(sink)
	root.connectPorts(root_in, sink.inp)
	Sender.send(root, (0, [], 0))
	assert root.myTimeAdvance == 5.0
	Sender.send(root, ({root_in: 1}, [], 2.0))
	assert sink.myTimeAdvance == 12.0
	assert root.myTimeAdvance == 12.0
	assert_scheduler_consistent(root)
	print("OK test_external_transition_updates_scheduler_time_advance")


def test_coupled_output_scheduling_updates_sink():
	root = Root()
	source = Source()
	sink = Sink()
	root.addSubModel(source)
	root.addSubModel(sink)
	root.connectPorts(source.out, sink.inp)

	simulator = DummySimulator(root)
	BagBasedPyDEVSSimStrategy(simulator).simulate(T=5.0)
	assert source.count == 5
	assert len(sink.received) == 5
	assert [value for _elapsed, value in sink.received] == [0, 1, 2, 3, 4]
	assert sink.myTimeAdvance == 15.0
	assert root.myTimeAdvance == 6.0
	assert_scheduler_consistent(root)
	print("OK test_coupled_output_scheduling_updates_sink")


def test_nested_scheduler_tracks_nested_events():
	root = Root()
	sub = Root()
	fast = Timed("fast", 1.0)
	slow = Timed("slow", 3.0)
	sub.addSubModel(fast)
	sub.addSubModel(slow)
	other = Timed("other", 2.0)
	root.addSubModel(sub)
	root.addSubModel(other)

	Sender.send(root, (0, [], 0))
	assert root.myTimeAdvance == 1.0
	assert sub.myTimeAdvance == 1.0
	assert_scheduler_consistent(root)

	Sender.send(root, (1, {}, 1.0))
	assert (fast.count, slow.count, other.count) == (1, 0, 0)
	assert root.myTimeAdvance == 2.0
	assert sub.myTimeAdvance == 2.0
	assert_scheduler_consistent(root)

	Sender.send(root, (1, {}, 2.0))
	assert (fast.count, slow.count, other.count) == (2, 0, 0)
	assert root.myTimeAdvance == 2.0
	assert sub.myTimeAdvance == 3.0
	assert_scheduler_consistent(root)

	Sender.send(root, (1, {}, 2.0))
	assert (fast.count, slow.count, other.count) == (2, 0, 1)
	assert root.myTimeAdvance == 3.0
	assert_scheduler_consistent(root)

	Sender.send(root, (1, {}, 3.0))
	assert (fast.count, slow.count, other.count) == (3, 0, 1)
	assert root.myTimeAdvance == 3.0
	assert sub.myTimeAdvance == 3.0
	assert_scheduler_consistent(root)

	Sender.send(root, (1, {}, 3.0))
	assert (fast.count, slow.count, other.count) == (3, 1, 1)
	assert root.myTimeAdvance == 4.0
	assert sub.myTimeAdvance == 4.0
	assert_scheduler_consistent(root)

	root = Root()
	sub = Root()
	fast = Timed("fast", 1.0)
	slow = Timed("slow", 3.0)
	sub.addSubModel(fast)
	sub.addSubModel(slow)
	other = Timed("other", 2.0)
	root.addSubModel(sub)
	root.addSubModel(other)
	simulator = DummySimulator(root)
	BagBasedPyDEVSSimStrategy(simulator).simulate(T=3.5)
	assert (fast.count, slow.count, other.count) == (3, 1, 1)
	assert root.myTimeAdvance == 4.0
	assert_scheduler_consistent(root)
	print("OK test_nested_scheduler_tracks_nested_events")


if __name__ == "__main__":
	print("Running PyDEVS kernel tests...\n")

	test_resolver_cache_returns_bound_methods_for_each_instance()
	test_select_uses_priority_list_and_component_order()
	test_bag_based_simulation_handles_decorated_models()
	test_bag_based_ntl_stops_when_model_becomes_passive()
	test_incremental_scheduler_preserves_simultaneous_order_and_priority()
	test_custom_select_receives_component_order()
	test_zero_delay_transition_stays_imminent()
	test_external_transition_updates_scheduler_time_advance()
	test_coupled_output_scheduling_updates_sink()
	test_nested_scheduler_tracks_nested_events()

	print("\nAll tests passed!")
