"""Colliculus: finds the questions worth asking in your AI chats and lets them grow with your answers."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("drthimble-colliculus").partition("+")[0]  # without the build of a package it came from
except PackageNotFoundError:  # run from the source code without an installation
    __version__ = ""
