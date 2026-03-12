import tomllib
from pathlib import Path

from app.core.config import settings


def get_project_info():
    root_path = Path(__file__).resolve().parents[3]
    pyproject_path = root_path / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)
    return data["project"]


def print_banner():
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

    info_text = f"""
    {c_green}🚀 {name} is ready to serve!{c_reset}
    ----------------------------------------------------
    📦 Version  : {c_bold}{version}{c_reset}
    🔧 Mode     : {c_yellow}{settings.MODE}{c_reset}
    📡 Docs     : http://{settings.server.host}:{settings.server.port}/docs
    📡 Redoc    : http://{settings.server.host}:{settings.server.port}/redoc
    ----------------------------------------------------
    """
    print(f"{c_cyan}{ascii_art}{c_reset}{info_text}")
