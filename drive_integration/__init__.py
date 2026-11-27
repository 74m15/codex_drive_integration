"""Compatibility imports for projects using the former package name."""
from importlib import import_module
from sys import modules

from pacfs.drive import *
from pacfs.drive import __all__

for _name in ("google", "onedrive", "_files", "_http", "_navigation", "_progress", "_search"):
    modules[f"{__name__}.{_name}"] = import_module(f"pacfs.drive.{_name}")
