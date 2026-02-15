import tomllib
from pathlib import Path

from app.core.config import settings


def get_project_info():
    try:
        root_path = Path(__file__).resolve().parent.parent.parent
        with open(root_path / "pyproject.toml", "rb") as f:
            data = tomllib.load(f)
        return data["project"]
    except Exception:
        return {"name": settings.PROJECT_NAME, "version": "0.0.0"}


def print_banner():
    info = get_project_info()
    version = info.get("version", "0.0.0")
    # 注意：這裡改成從 settings.PROJECT_NAME 讀取
    name = info.get("name", settings.PROJECT_NAME).upper()

    c_cyan = "\033[96m"
    c_green = "\033[92m"
    c_yellow = "\033[33m"
    c_reset = "\033[0m"
    c_bold = "\033[1m"

    # 使用 Raw String (r"") 避免反斜線跳脫問題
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
    📦 Version : {c_bold}{version}{c_reset}
    🔧 Mode    : {c_yellow}{settings.MODE}{c_reset}
    📡 Docs    : http://{settings.server.host}:{settings.server.port}/docs
    ----------------------------------------------------
    """
    print(f"{c_cyan}{ascii_art}{c_reset}{info_text}")
