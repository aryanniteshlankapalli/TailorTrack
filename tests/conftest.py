"""Lets the helper tests run on CI machines without a display or tkinter.

Only the GUI library is replaced; every function under test is the real code.
On a normal machine with customtkinter installed, the real library is used.
"""
import sys
import types

try:
    import customtkinter  # noqa: F401
except ImportError:
    class _Widget:
        def __init__(self, *args, **kwargs):
            pass

        def __getattr__(self, name):
            return lambda *a, **k: None

    stub = types.ModuleType("customtkinter")
    stub.__getattr__ = lambda name: _Widget if name[:1].isupper() else (lambda *a, **k: None)
    sys.modules["customtkinter"] = stub
