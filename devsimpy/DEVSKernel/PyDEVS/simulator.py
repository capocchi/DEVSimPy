#!/usr/bin/env python3
# -*- coding: utf-8 -*-

###############################################################################
# simulator.py --- Classes and Tools for 'Classic' DEVS Model Spec
#                     --------------------------------
#                            Copyright (c) 2025
#                            Laurent Capocchi
#							 SPE UMR CNRS 6134
#                       Corsican University (France)
#                     --------------------------------
# Version                                        last modified: 09/27/2025
###############################################################################
# NOTES:
# To mesure the performance of the simulator, one can use:
# conda install -c anaconda snakeviz
# python -m CProfile -o profile.out devsimpy-nogui.py <model.dsp> 100 && snakeviz profile.out 
###############################################################################

from itertools import *

from functools import cache
import builtins
import heapq

from .DEVS import CoupledDEVS
from PluginManager import PluginManager

### avec ce flag les simulation en nogui sont plus rapides
ENABLE_SIM_LOGS = getattr(builtins,'GUI_FLAG', True)

###############################################################################
# GLOBAL VARIABLES AND FUNCTIONS
###############################################################################

def sim_log(event, **kwargs):
    if ENABLE_SIM_LOGS:
        PluginManager.trigger_event(event, **kwargs)

def Error(message ='', esc=1):
	"""Error-handling function: reports an error and exits interpreter if
	esc evaluates to true.

	To be replaced later by exception-handling mechanism.
	"""
	from sys import exit, stderr
	stderr.write("ERROR: %s\n" % message)
	if esc: exit(1)

@cache
def _resolve_transition_name(cls, kind):
    """Resolve the transition method name once per model class and kind."""
    for name in dir(cls):
        method = getattr(cls, name, None)
        if callable(method) and getattr(method, "__devs_transition__", None) == kind:
            return name

    if kind == "internal":
        return "intTransition"
    if kind == "external":
        return "extTransition"
    raise ValueError(f"Unknown transition kind: {kind}")


def resolve_transition(model, kind):
    """Prefer decorated transition, else keep legacy method name."""
    return getattr(model, _resolve_transition_name(model.__class__, kind))


@cache
def _resolve_handler_name(cls, kind):
    """Resolve the handler method name once per model class and kind."""
    for name in dir(cls):
        method = getattr(cls, name, None)
        if callable(method) and getattr(method, "__devs_handler__", None) == kind:
            return name

    if kind == "output":
        return "outputFnc"
    if kind == "time_advance":
        return "timeAdvance"
    raise ValueError(f"Unknown handler kind: {kind}")


def resolve_handler(model, kind):
    """Prefer decorated handler, else keep legacy method name."""
    return getattr(model, _resolve_handler_name(model.__class__, kind))


def _clear_imminent(cDEVS):
    """Clear the imminent-children bag of a coupled model."""
    cDEVS.immChildren.clear()
    cDEVS._pydevs_imm_set.clear()
    cDEVS._pydevs_imm_pos.clear()
    cDEVS._pydevs_bag_heap.clear()


def _add_imminent(cDEVS, child):
    """Add a child to the imminent-children bag."""
    imm_set = cDEVS._pydevs_imm_set
    if child in imm_set:
        return
    imm_set.add(child)
    cDEVS._pydevs_imm_pos[child] = len(cDEVS.immChildren)
    cDEVS.immChildren.append(child)
    heapq.heappush(cDEVS._pydevs_bag_heap, (cDEVS._pydevs_index[child], child))


def _remove_imminent(cDEVS, child):
    """Remove a child from the imminent-children bag in O(1)."""
    imm_set = cDEVS._pydevs_imm_set
    if child not in imm_set:
        return
    imm_set.remove(child)
    pos = cDEVS._pydevs_imm_pos.pop(child)
    imm_child = cDEVS.immChildren.pop()
    if pos < len(cDEVS.immChildren):
        cDEVS.immChildren[pos] = imm_child
        cDEVS._pydevs_imm_pos[imm_child] = pos


def _build_scheduler(cDEVS):
    """Build the incremental event scheduler for *cDEVS*."""
    cDEVS._pydevs_ready = False
    heap = []
    versions = {}
    times = {}
    index = {}

    for i, child in enumerate(cDEVS.componentSet):
        ta = child.myTimeAdvance
        versions[child] = 1
        times[child] = ta
        index[child] = i
        heap.append((ta, i, child, 1))

    heapq.heapify(heap)
    cDEVS._pydevs_heap = heap
    cDEVS._pydevs_versions = versions
    cDEVS._pydevs_times = times
    cDEVS._pydevs_index = index
    cDEVS._pydevs_min = INFINITY
    cDEVS._pydevs_imm_set = set()
    cDEVS._pydevs_imm_pos = {}
    cDEVS._pydevs_bag_heap = []
    cDEVS.immChildren = []
    _refresh_imminent(cDEVS)
    cDEVS.myTimeAdvance = cDEVS._pydevs_min
    cDEVS._pydevs_ready = True


def _refresh_imminent(cDEVS):
    """Find the next event time from the heap and rebuild the imminent bag."""
    heap = cDEVS._pydevs_heap
    versions = cDEVS._pydevs_versions
    times = cDEVS._pydevs_times

    while heap:
        ta, _i, child, version = heap[0]
        if versions.get(child) == version and times.get(child) == ta:
            break
        heapq.heappop(heap)

    _clear_imminent(cDEVS)
    if not heap:
        cDEVS._pydevs_min = INFINITY
        return

    min_ta = heap[0][0]
    cDEVS._pydevs_min = min_ta
    kept = []
    while heap and heap[0][0] == min_ta:
        entry = heapq.heappop(heap)
        ta, _i, child, version = entry
        if versions.get(child) == version and times.get(child) == ta:
            _add_imminent(cDEVS, child)
            kept.append(entry)
    for entry in kept:
        heapq.heappush(heap, entry)


def _update_scheduler_child(cDEVS, child):
    """Update the scheduler after a direct child changed its time advance."""
    times = cDEVS._pydevs_times
    if child not in times:
        return
    new_ta = child.myTimeAdvance
    if times[child] == new_ta:
        return

    times[child] = new_ta
    versions = cDEVS._pydevs_versions
    version = versions.get(child, 0) + 1
    versions[child] = version
    heapq.heappush(
        cDEVS._pydevs_heap,
        (new_ta, cDEVS._pydevs_index[child], child, version),
    )

    min_ta = cDEVS._pydevs_min
    if new_ta < min_ta:
        cDEVS._pydevs_min = new_ta
        _clear_imminent(cDEVS)
        _add_imminent(cDEVS, child)
    elif new_ta == min_ta:
        _add_imminent(cDEVS, child)
    else:
        _remove_imminent(cDEVS, child)
        if not cDEVS._pydevs_imm_set:
            _refresh_imminent(cDEVS)


def _ensure_scheduler(cDEVS):
    """Build the scheduler lazily after snapshot restoration or re-init."""
    if (
        not getattr(cDEVS, "_pydevs_ready", False)
        or len(cDEVS._pydevs_index) != len(cDEVS.componentSet)
    ):
        _build_scheduler(cDEVS)


def _finalize_scheduler(cDEVS):
    """Finalize the next event time and imminent bag after a transition."""
    if not cDEVS._pydevs_imm_set:
        _refresh_imminent(cDEVS)
    cDEVS.myTimeAdvance = cDEVS._pydevs_min


def _notify_parent(model):
    """Notify the parent coupled solver that *model* changed schedule."""
    parent = getattr(model, "parent", None)
    if parent is not None and getattr(parent, "_pydevs_ready", False):
        _update_scheduler_child(parent, model)


def _select_active_child(cDEVS):
    """Select the active child using the incremental imminent bag."""
    imm_set = cDEVS._pydevs_imm_set
    if not imm_set:
        return cDEVS.select(cDEVS.immChildren)

    model_dict = getattr(cDEVS, "__dict__", None)
    is_default_select = (
        getattr(type(cDEVS), "select", None) is CoupledDEVS.select
        and (model_dict is None or "select" not in model_dict)
    )
    if not is_default_select:
        ordered = [child for child in cDEVS.componentSet if child in imm_set]
        cDEVS.immChildren = ordered
        cDEVS._pydevs_imm_pos = {child: i for i, child in enumerate(ordered)}
        return cDEVS.select(ordered)

    priority_list = getattr(cDEVS, "PRIORITY_LIST", None)
    if priority_list:
        for child in priority_list:
            if child in imm_set:
                return child

    bag_heap = cDEVS._pydevs_bag_heap
    while bag_heap:
        _index, child = bag_heap[0]
        if child in imm_set:
            return child
        heapq.heappop(bag_heap)
    return next(iter(imm_set))

###############################################################################
# SIMULATOR CLASSES
###############################################################################

class Sender:
	"""
	Optimized Sender class with non-parallel execution.
	"""

	@staticmethod
	def send(d, msg):
		""" Dispatch messages to the right solver. """
		if isinstance(d, CoupledDEVS):
			CS = CoupledSolver()
			return CS.receive(d, msg)
		else:
			AS = AtomicSolver()
			r = AS.receive(d, msg)
			sim_log("SIM_BLINK", model=d, msg=msg)
			sim_log("SIM_TEST", model=d, msg=msg)
			return r

class AtomicSolver:
	"""Simulator for atomic-DEVS.

		Singleton class.

		Atomic-DEVS can receive three types of messages: $(i,t)$, $(x,t)$ and
		$(*,t)$. The latter is the only one that triggers another message-
		sending, namely, $(y,t)$ is sent back to the parent coupled-DEVS. This is
		actually implemented as a return value (to be completed).
	"""
	_instance = None
	def __new__(cls, *args, **kwargs):
		if not cls._instance:
			cls._instance=super(AtomicSolver, cls).__new__(cls,*args, **kwargs)
		return cls._instance

	###
	@staticmethod
	def receive(aDEVS, msg):

		# For any received message, the time {\tt t} (time at which the message
		# is sent) is the second item in the list {\tt msg}.
		t = msg[2]

		# $(*,\,t)$ message --- triggers internal transition and returns
		# $(y,\,t)$ message for parent coupled-DEVS:
		if msg[0] == 1:
			time_next = aDEVS.timeNext
			if t != time_next:
				Error("Bad synchronization...1", 1)
				
			my_output = {}
			aDEVS.myOutput = my_output
			output_fn = resolve_handler(aDEVS, "output")
			output_fn()

			time_last = aDEVS.timeLast
			aDEVS.elapsed = t - time_last

			transition_fn = resolve_transition(aDEVS, "internal")
			transition_fn()

			aDEVS.timeLast = t
			ta_fn = resolve_handler(aDEVS, "time_advance")
			aDEVS.myTimeAdvance = ta_fn()
			aDEVS.timeNext = aDEVS.timeLast + aDEVS.myTimeAdvance
			if aDEVS.myTimeAdvance != INFINITY: aDEVS.myTimeAdvance += t
			aDEVS.elapsed = 0
			_notify_parent(aDEVS)

			# The SIM_VERBOSE event occurs
			sim_log("SIM_VERBOSE", model=aDEVS, msg=0)

			# Return the DEVS' output to the parent coupled-DEVS (rather than
			# sending $(y,\,t)$ message).
			return aDEVS.myOutput

		# ${x,\,t)$ message --- triggers external transition, where $x$ is the
		# input dictionnary to the DEVS:
		elif isinstance(msg[0], dict):
			if not(aDEVS.timeLast <= t <= aDEVS.timeNext):
				Error("Bad synchronization...2", 1)

			aDEVS.myInput = msg[0]

			# update elapsed time. This is necessary for the call to the external
			# transition function, which is used to update the DEVS' state.
			aDEVS.elapsed = t - aDEVS.timeLast
			transition_fn = resolve_transition(aDEVS, "external")
			transition_fn()

			# Udpate time variables:
			aDEVS.timeLast = t
			ta_fn = resolve_handler(aDEVS, "time_advance")
			aDEVS.myTimeAdvance = ta_fn()
			aDEVS.timeNext = aDEVS.timeLast + aDEVS.myTimeAdvance
			if aDEVS.myTimeAdvance != INFINITY: aDEVS.myTimeAdvance += t
			aDEVS.elapsed = 0
			_notify_parent(aDEVS)

			# The SIM_VERBOSE event occurs
			PluginManager.trigger_event("SIM_VERBOSE", model=aDEVS, msg=1)

		# $(i,\,t)$ message --- sets origin of time at {\tt t}:
		elif msg[0] == 0:
			aDEVS.timeLast = t - aDEVS.elapsed
			ta_fn = resolve_handler(aDEVS, "time_advance")
			aDEVS.myTimeAdvance = ta_fn()
			aDEVS.timeNext = aDEVS.timeLast + aDEVS.myTimeAdvance
			if aDEVS.myTimeAdvance != INFINITY: aDEVS.myTimeAdvance += t
			_notify_parent(aDEVS)

		else:
			Error("Unrecognized message", 1)

###############################################################################

class CoupledSolver(Sender):
	"""Simulator (coordinator) for coupled-DEVS.

	Coupled-DEVS can receive the same three types of messages as for atomic-
	DEVS, plus the $(y,t)$ message. The latter is implemented as a returned
	value rather than a message. This is possible because the $(y,t)$ message
	is always sent to a coupled-DEVS in response from its sending a $(*,t)$
	message. (This implementation makes it possible to easily distinguish
	$(y,t)$ from $(x,t)$ messages... to be completed)
	Description of eventList and dStar (to be completed)
	"""

	_instance = None
	def __new__(cls, *args, **kwargs):
		if not cls._instance:
			cls._instance = super(Sender, cls).__new__(cls, *args, **kwargs)
		return cls._instance

	def send(self, Y, cDEVS, t):
		send = Sender.send

		cDEVS.timeLast = t
		cDEVS.myTimeAdvance = INFINITY
		cDEVS.myOutput.clear()

		imm = cDEVS.immChildren

		X = {}
		for p, a in Y.items():
			for pp in p.outLine:
				b = pp.host
				if b in X:
					X[b].append((pp, a))
				else:
					X[b] = [(pp, a)]

				if b is CoupledDEVS:
					cDEVS.myOutput[b] = a

		# Conversion minimale en dict juste avant l’envoi
		for m, val in X.items():
			if len(val) == 1:
				# cas le plus fréquent → évite dict() lourd
				send(m, ({val[0][0]: val[0][1]}, imm, t))
			else:
				send(m, (dict(val), imm, t))

	###
	def receive(self, cDEVS, msg):

		send = Sender.send

		# For any received message, the time {\tt t} (time at which the message
		# is sent) is the second item in the list {\tt msg}.
		t = msg[2]

		# $(*,\,t)$ message --- triggers internal transition and returns
		# $(y,\,t)$ message for parent coupled-DEVS:
		if msg[0] == 1:
			if t != cDEVS.myTimeAdvance:
				Error("Bad synchronization...3", 1)

			# Build the list {\tt immChildren} of {\sl imminent children\/} based
			# on the sorted event-list, and select the active-child {\tt dStar}.
			# The coupled-DEVS {\tt select} function is used to decide the active-child.
			_ensure_scheduler(cDEVS)

			try:
				dStar = _select_active_child(cDEVS)
			# si pas d'imminentChildren il faut stoper la simulation
			except IndexError:
				raise IndexError

			# Send $(*,\,t)$ message to active children, which returns (or sends
			# back) message $(y,\,t)$. In the present implementation, just the
			# sub-DEVS output dictionnary $y$ is returned and stored in {\tt Y}:

			self.send(send(dStar, msg), cDEVS, t)
			_finalize_scheduler(cDEVS)
			_notify_parent(cDEVS)

			return cDEVS.myOutput

		# ${x,\,t)$ message --- triggers external transition, where $x$ is the
		# input dictionnary to the DEVS:
		elif isinstance(msg[0], dict):
			if not(cDEVS.timeLast <= t <= cDEVS.myTimeAdvance):
				Error("Bad synchronization...4", 1)

			_ensure_scheduler(cDEVS)
			cDEVS.myInput = msg[0]

			# Send $(x,\,t)$ messages to those sub-DEVS influenced by the coupled-
			# DEVS input ports (ref. {\tt EIC}). This is essentially the same code
			# as above that also updates the coupled-DEVS' time variables in
			# parallel.

			self.send(cDEVS.myInput, cDEVS, t)
			_finalize_scheduler(cDEVS)
			_notify_parent(cDEVS)

		# $(i,\,t)$cDEVS.myOutput message --- sets origin of time at {\tt t}:
		elif msg[0] == 0:
			# Rebuild event-list and update time variables, by sending the
			# initialization message to all the children of the coupled-DEVS. Note
			# that the event-list is not sorted here, but only when the list of
			# {\sl imminent children\/} is needed. Also note that {\tt None} is
			# defined as bigger than any number in Python (stands for $+\infty$).
			cDEVS.timeLast = 0
			cDEVS.myTimeAdvance = INFINITY
			cDEVS._pydevs_ready = False

			for d in cDEVS.componentSet:
				send(d, msg)
				cDEVS.timeLast = max(cDEVS.timeLast, d.timeLast)

			_build_scheduler(cDEVS)
			_notify_parent(cDEVS)

		else:
			Error("Unrecognized message", 1)

###############################################################################

class Simulator:
	""" Simulator(model)

		Associates a hierarchical DEVS model with the simulation engine.
		To simulate the model, use simulate(T) strategy method.
	"""

	###
	def __init__(self, model = None):
		"""Constructor.

		model is an instance of a valid hierarchical DEVS model. The
		constructor stores a local reference to this model and augments it with
		time variables required by the simulator.
		"""

		self.model = model
		self.__augment(self.model)

	###
	def __augment(self, d = None):
		"""Recusively augment model d with time variables.
		"""

		# {\tt timeLast} holds the simulation time when the last event occured
		# within the given DEVS, and (\tt myTimeAdvance} holds the amount of time until
		# the next event.
		d.timeLast = d.myTimeAdvance = 0.

		if isinstance(d, CoupledDEVS):
			# {\tt eventList} is the list of pairs $(tn_d,\,d)$, where $d$ is a
			# reference to a sub-model of the coupled-DEVS and $tn_d$ is $d$'s
			# time of next event.
			for subd in d.componentSet:
				self.__augment(subd)

	def send(self, d, msg):
		return Sender.send(d, msg)
