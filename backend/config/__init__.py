"""Config package.  Re-exports the public API for clean imports.

Usage::

    from backend.config import get_settings, Settings
"""

from backend.config.settings import Settings, get_settings

__all__ = ["Settings", "get_settings"]
