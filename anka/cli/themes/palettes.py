"""
Anka CLI Theme Engine & Palette Definitions
"""

from dataclasses import dataclass
from typing import Dict, Any


@dataclass(frozen=True)
class ThemePalette:
    name: str
    primary: str
    secondary: str
    accent: str
    success: str
    warning: str
    error: str
    background: str
    surface: str
    text: str


CYBER_THEME = ThemePalette(
    name="anka_cyber",
    primary="#00F0FF",      # Cyan
    secondary="#7000FF",    # Deep Purple
    accent="#FF007A",       # Neon Pink
    success="#00FF66",      # Emerald Green
    warning="#FFB800",      # Amber
    error="#FF003C",        # Crimson
    background="#0B0E14",   # Deep Obsidian
    surface="#1A1F2C",      # Dark Slate
    text="#E2E8F0",         # Slate White
)

DARK_THEME = ThemePalette(
    name="anka_dark",
    primary="#3B82F6",
    secondary="#6366F1",
    accent="#EC4899",
    success="#10B981",
    warning="#F59E0B",
    error="#EF4444",
    background="#18181B",
    surface="#27272A",
    text="#F4F4F5",
)

THEMES: Dict[str, ThemePalette] = {
    "anka_cyber": CYBER_THEME,
    "anka_dark": DARK_THEME,
}


class ThemeEngine:
    """Manages active theme palette resolution for Rich and Textual rendering."""

    def __init__(self, theme_name: str = "anka_cyber") -> None:
        self._palette = THEMES.get(theme_name, CYBER_THEME)

    @property
    def palette(self) -> ThemePalette:
        return self._palette

    def set_theme(self, theme_name: str) -> None:
        if theme_name in THEMES:
            self._palette = THEMES[theme_name]
