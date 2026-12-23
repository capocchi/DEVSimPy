# -*- coding: utf-8 -*- # noqa: UP009


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# Factory.py ---
#                    --------------------------------
#                            Copyright (c) 2020
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                        last modified: 09/10/20
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GLOBAL VARIABLES AND FUNCTIONS
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

import builtins

if GUI_FLAG:  # type: ignore  # noqa: F821
	import wx

	_ = wx.GetTranslation
else:
	import gettext

	_ = gettext.gettext

import threading
import sys
import traceback
import os
import time
import psutil

# to send event
from pubsub import pub

from Utilities import playSound, NotificationMessage
from DEVSKernel.Strategies import *
from Decorators import hotshotit


def elapsed_since(start):
	return time.strftime("%H:%M:%S", time.gmtime(time.time() - start))


def get_total_ram():
	"""Total memory (RAM) on the machine

	Returns:
		_type_: _description_
	"""

	ram_info = psutil.virtual_memory()
	return ram_info.total / 1048576  # Convert bytes to Mb
	# return ram_info.total / (1024 ** 3)  # Convert bytes to GB


def get_process_memory():
	process = psutil.Process(os.getpid())
	mem_bytes = process.memory_info().rss
	return float(mem_bytes) / 1048576  # Convert bytes to Mb


def elapsed_since(start_time):  # noqa: F811
	# Fonction pour calculer le temps écoulé
	return time.time() - start_time


def simulator_factory(
	model,
	strategy,
	prof,
	ntl,
	verbose,
	dynamic_structure_flag,
	real_time_flag,
	snapshot=None,
):
	"""Preventing direct creation for Simulator
	disallow direct access to the classes

	``snapshot`` is an optional suspended-simulation payload (see
	``SimulationSnapshot.py``).  When given, the selected strategy resumes the
	simulation at the saved clock instead of re-initializing it at t=0.
	"""

	# ### find the correct simulator module depending on the
	# for pydevs_dir, _ in list(getattr(builtins,'DEVS_DIR_PATH_DICT').items()):
	# 	if pydevs_dir == DEFAULT_DEVS_DIRNAME:

	# 		from DEVSKernel.PyDEVS.simulator import Simulator as BaseSimulator

	module_name = f"DEVSKernel.{DEFAULT_DEVS_DIRNAME}.simulator"  # type: ignore

	try:
		module = importlib.import_module(module_name)
		BaseSimulator = getattr(module, "Simulator", None)
	except (ImportError, AttributeError) as e:
		sys.stderr.write(_(f"\nFailed to load simulator from {module_name}: {e}\n"))  # noqa: INT001
		return None

	class Simulator(BaseSimulator):
		"""Simulator class which is a wrapper for the BaseSimulator class."""

		###
		def __init__(self, model):
			"""Constructor."""

			BaseSimulator.__init__(self, model)

			self.model = model
			self.__algorithm = OriginalPyDEVSSimStrategy(self)

		def simulate(self, T=100000000):
			"""Simulate for T"""
			return self.__algorithm.simulate(T)

		def getMaster(self):
			"""Get the master DEVS model."""
			return self.model

		def setMaster(self, model):
			"""Set the DEVS master model."""
			self.model = model

		def setAlgorithm(self, s):
			"""Set the simulation algo."""
			self.__algorithm = s

		def getAlgorithm(self):
			"""Get the selected simlation algo."""
			return self.__algorithm

	class SimulationThread(threading.Thread, Simulator):
		"""
		Thread for DEVS simulation task.
		"""

		def __init__(
			self,
			model=None,
			strategy="",
			prof=False,
			ntl=False,
			verbose=False,
			dynamic_structure_flag=False,
			real_time_flag=False,
			snapshot=None,
		):
			"""Constructor."""
			threading.Thread.__init__(self)
			Simulator.__init__(self, model)

			### local copy
			self.strategy = strategy
			self.prof = prof
			self.ntl = ntl
			self.verbose = verbose
			self.dynamic_structure_flag = dynamic_structure_flag
			self.real_time_flag = real_time_flag

			### suspended simulation payload (None for a fresh simulation)
			self.snapshot = snapshot
			self.kernel = DEFAULT_DEVS_DIRNAME  # type: ignore

			### snapshot request protocol used to capture a consistent state
			self.snapshot_request = threading.Event()
			self.snapshot_ready = threading.Event()
			self.snapshot_data = None
			self.snapshot_error = None
			self.simulation_error = None

			# self.deamon = True

			self.end_flag = False
			self.thread_suspend = False
			self.sleep_time = 0.0
			self.thread_sleep = False
			self.cpu_time = -1

			self.mem_before = get_process_memory()
			self.start_time = time.time()

			self.start()

		@hotshotit
		def run(self):
			"""Run thread."""

			### define the simulation strategy
			args = {"simulator": self}
			### TODO: isinstance(self, PyDEVSSimulator)

			# Get the strategy dictionary for the current DEVS package
			strategy_dict = getattr(builtins, f"{DEFAULT_DEVS_DIRNAME.upper()}_SIM_STRATEGY_DICT")  # type: ignore

			# Check if strategy_dict is nested (for BrokerDEVS) or flat (for PyDEVS/PyPDEVS)
			if isinstance(strategy_dict.get(self.strategy, {}), dict):
				# Nested structure (BrokerDEVS): strategy points to message format
				# Get the selected broker and message format from builtins
				msg_format = getattr(builtins, "SELECTED_MESSAGE_FORMAT", self.strategy)
				broker = getattr(
					builtins,
					"SELECTED_BROKER",
					next(iter(strategy_dict.get(msg_format, {})))
					if strategy_dict.get(msg_format)
					else "Kafka",
				) 
				cls_str = eval(strategy_dict[msg_format][broker])
			else:
				# Flat structure (PyDEVS/PyPDEVS): strategy points directly to class string
				cls_str = eval(strategy_dict[self.strategy])

			self.setAlgorithm(cls_str(*(), **args))

			while not self.end_flag:
				### traceback exception engine for .py file
				try:
					self.simulate(self.model.FINAL_TIME)
				except Exception:  
					self.terminate(error=True, msg=sys.exc_info())

		def terminate(self, error=False, msg=None):
			"""Thread termination routine
			param error: False if thread is terminate without error
			param msg: message to submit
			"""

			if not self.end_flag:
				if error:
					###for traceback
					etype = msg[0]
					evalue = msg[1]
					self.simulation_error = evalue
					etb = traceback.extract_tb(msg[2])
					sys.stderr.write("Error in routine: your routine here\n")
					sys.stderr.write("Error Type: " + str(etype) + "\n")
					sys.stderr.write("Error Value: " + str(evalue) + "\n")
					sys.stderr.write("Traceback: " + str(etb) + "\n")

					### only for displayed application (-nogui)
					if GUI_FLAG:  # type: ignore
						wx.CallAfter(pub.sendMessage, "error", msg=msg)

						### error sound
						wx.CallAfter(playSound, SIMULATION_ERROR_SOUND_PATH)  # type: ignore
				else:
					for m in [
						a
						for a in list(self.model.getFlatComponentSet().values())
						if hasattr(a, "finish")
					]:
						### call finished method
						if GUI_FLAG:  # type: ignore
							try:
								pub.sendMessage("%d.finished" % (id(m)))  # noqa: UP031
							except Exception:  
								try:
									pub.sendMessage("%d.finished" % (id(m)), msg="")  # noqa: UP031
								except Exception:  # noqa: S110
									pass
						else:
							m.finish(None)

					### resionly for displayed application (-nogui)
					if GUI_FLAG:  # type: ignore
						if self.prof:
							try:
								NotificationMessage(
									_("Information"),
									_("Profiling report is available on Options->Profile"),
									None,
									timeout=5,
								)
							except Exception:  
								NotificationMessage(
									"Information",
									"Profiling report is available on Options->Profile",
									None,
									timeout=5,
								)

						wx.CallAfter(playSound, SIMULATION_SUCCESS_SOUND_PATH)  # type: ignore

			if not GUI_FLAG:  # type: ignore
				elapsed_time = elapsed_since(self.start_time)
				mem_after = get_process_memory()

				print(
					{
						"mem_before_in_MB": self.mem_before,
						"mem_after_in_MB": mem_after,
						"men_consumed_in_MB": mem_after - self.mem_before,
						"exec_time": elapsed_time,
					}
				)

			self.end_flag = True
			### release the strategy if it is waiting in a suspend loop
			self.thread_suspend = False

		def set_sleep(self, sleeptime):
			"""Set the sleep."""
			self.thread_sleep = True
			self._sleeptime = sleeptime

		def suspend(self):
			"""Suspend the Thread."""
			# main_thread = threading.currentThread()
			# for t in threading.enumerate():
			# 	t.thread_suspend = True

			self.thread_suspend = True

		def resume_thread(self):
			"""Resume the Thread."""
			self.thread_suspend = False

		def _on_suspend_point(self, clock=None):
			"""Called by a strategy when it reaches a suspend point.

			The call happens between two simulation steps, so the model state
			is consistent.  If a snapshot was requested, the state is captured
			here (on the simulation thread) and handed back to the GUI thread.
			"""

			if not self.snapshot_request.is_set():
				return

			try:
				from SimulationSnapshot import capture_snapshot

				self.snapshot_data = capture_snapshot(
					self.getMaster(),
					clock=clock,
					kernel=self.kernel,
					settings=self.get_snapshot_settings(),
				)
			except Exception as error:
				self.snapshot_error = error
			finally:
				self.snapshot_request.clear()
				self.snapshot_ready.set()

		def get_snapshot_settings(self):
			"""Return the simulation settings stored in a snapshot."""

			return {
				"strategy": self.strategy,
				"ntl": self.ntl,
				"verbose": self.verbose,
				"prof": self.prof,
				"dynamic_structure": self.dynamic_structure_flag,
				"real_time": self.real_time_flag,
				"final_time": getattr(self.model, "FINAL_TIME", None),
			}

		def _consume_snapshot_error(self):
			"""Return and clear the error raised by the snapshot capture."""

			error = self.snapshot_error
			self.snapshot_error = None
			return error

		def request_snapshot(self, timeout=15.0):
			"""Suspend the simulation if needed and return its snapshot.

			Raises :class:`TimeoutError` when the strategy does not reach a
			suspend point in time, and re-raises the capture error, if any.
			"""

			if self.end_flag:
				raise RuntimeError("the simulation is already finished")

			### make sure the strategy will enter its suspend branch
			self.thread_suspend = True
			self.snapshot_data = None
			self.snapshot_error = None
			self.snapshot_ready.clear()
			self.snapshot_request.set()

			if not self.snapshot_ready.wait(timeout):
				self.snapshot_request.clear()
				raise TimeoutError("the simulation did not reach a suspend point")

			error = self._consume_snapshot_error()
			if error is not None:
				raise error

			return self.snapshot_data

		def get_elapsed_time(self):
			"""Retourne le temps écoulé depuis le début du thread."""
			return elapsed_since(self.start_time)

	return SimulationThread(
		model,
		strategy,
		prof,
		ntl,
		verbose,
		dynamic_structure_flag,
		real_time_flag,
		snapshot,
	)
