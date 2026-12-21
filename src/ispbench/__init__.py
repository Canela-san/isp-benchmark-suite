"""ISP Bench: measures the quality of an internet connection over time and compares connections."""

__version__ = "0.2.1"

APP_NAME = "ISP Bench"
APP_ID = "io.github.canela_san.ISPBench"
"""Reverse-DNS id used by the .desktop file, AppStream, the Wayland app_id and the MSIX package."""

METHOD_VERSION = 1
"""Version of the measurement methodology (docs/plano/03-metodologia.md, 3.15)."""

__all__ = ["APP_ID", "APP_NAME", "METHOD_VERSION", "__version__"]
