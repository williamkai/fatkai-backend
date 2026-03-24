import tomllib
from pathlib import Path
from typing import Any

from loguru import logger

from app.core.config import settings


def get_project_info() -> dict[str, Any]:
    root_path = Path(__file__).resolve().parents[3]
    pyproject_path = root_path / "pyproject.toml"
    try:
        with open(pyproject_path, "rb") as f:
            data = tomllib.load(f)
        return data.get("project", {})
    except Exception as e:
        logger.warning(f"⚠️ 無法讀取 pyproject.toml，將使用預設專案資訊。原因: {e}")
        return {}


def print_banner() -> None:
    info = get_project_info()
    version = info.get("version", "0.0.0")
    name = info.get("name", settings.PROJECT_NAME).upper()
    c_cyan = "\033[96m"
    c_green = "\033[92m"
    c_yellow = "\033[33m"
    c_reset = "\033[0m"
    c_bold = "\033[1m"
    ascii_art = r"""
    ░██       ░██ ░██░██ ░██ ░██
    ░██       ░██    ░██ ░██
    ░██  ░██  ░██ ░██░██ ░██ ░██ ░██████   ░█████████████
    ░██ ░████ ░██ ░██░██ ░██ ░██      ░██  ░██   ░██   ░██
    ░██░██ ░██░██ ░██░██ ░██ ░██ ░███████  ░██   ░██   ░██
    ░████   ░████ ░██░██ ░██ ░██░██   ░██  ░██   ░██   ░██
    ░███     ░███ ░██░██ ░██ ░██ ░█████░██ ░██   ░██   ░██
     """

    display_host = "127.0.0.1" if settings.server.host == "0.0.0.0" else settings.server.host  # noqa: S104

    if settings.MODE == "development":
        docs_text = f"""
    📡 Docs     : http://{display_host}:{settings.server.port}/docs
    📡 Redoc    : http://{display_host}:{settings.server.port}/redoc"""
    else:
        docs_text = f"""
    📡 Docs     : {c_yellow}Disabled in {settings.MODE} mode{c_reset}"""

    info_text = f"""
    {c_green}🚀 {name} is ready to serve!{c_reset}
    ----------------------------------------------------
    📦 Version  : {c_bold}{version}{c_reset}
    🔧 Mode     : {c_yellow}{settings.MODE}{c_reset}{docs_text}
    ----------------------------------------------------
    """
    print(f"{c_cyan}{ascii_art}{c_reset}{info_text}")
