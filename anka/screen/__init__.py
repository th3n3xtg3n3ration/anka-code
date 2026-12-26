"""
Anka Screen: a read-only local panel that shows what Anka is doing.
"""

from anka.screen.data import ScreenData
from anka.screen.server import ScreenServer, run_screen

__all__ = ["ScreenData", "ScreenServer", "run_screen"]
