"""worker 單元測試共用設定。

Pillow 只在 image-toon 依賴群組（見 pyproject.toml）；預設測試環境沒有它，而 consumer 模組會匯入 pipeline。
這裡在缺 Pillow 時放入最小 stub，讓不需要真實影像處理的 consumer／inventory 測試仍能執行；
需要真實 Pillow 的測試請用 pytest.importorskip("PIL")。
"""

import importlib.util
import sys
import types

if importlib.util.find_spec("PIL") is None:
    pil = types.ModuleType("PIL")
    pil_image = types.ModuleType("PIL.Image")

    class _Image:
        pass

    class _DecompressionBombError(Exception):
        pass

    pil_image.Image = _Image  # type: ignore[attr-defined]
    pil_image.DecompressionBombError = _DecompressionBombError  # type: ignore[attr-defined]
    pil.Image = pil_image  # type: ignore[attr-defined]
    sys.modules["PIL"] = pil
    sys.modules["PIL.Image"] = pil_image
