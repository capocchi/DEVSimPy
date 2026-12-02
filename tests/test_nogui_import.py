import subprocess
import sys
from pathlib import Path


PACKAGE_DIR = Path(__file__).resolve().parents[1] / "devsimpy"


def test_container_import_keeps_gui_disabled():
	code = """
import builtins
import config

builtins.__dict__.update(config.GLOBAL_SETTINGS)
builtins.__dict__.update(config.USER_SETTINGS)
builtins.GUI_FLAG = False

import Container

assert builtins.GUI_FLAG is False
assert hasattr(Container, "Diagram")
assert not hasattr(Container, "ShapeCanvas")
"""
	result = subprocess.run(
		[sys.executable, "-c", code],
		cwd=PACKAGE_DIR,
		capture_output=True,
		text=True,
		check=False,
		timeout=30,
	)

	assert result.returncode == 0, result.stderr


if __name__ == "__main__":
	test_container_import_keeps_gui_disabled()
	print("OK test_container_import_keeps_gui_disabled")
