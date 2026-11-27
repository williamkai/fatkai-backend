"""ISO BMFF（MP4、AVIF 共用容器）的 ftyp brand 解析；只解析，不判斷 MIME。"""

_FTYP_MARKER = b"ftyp"
# ftyp box 的理論長度不固定，但 brand 清單極短；掃描範圍設上限避免被偽造的 box size 帶著跑
_FTYP_SCAN_LIMIT = 64


def ftyp_brands(content: bytes) -> list[bytes]:
    """回傳 ftyp box 的 major brand 與 compatible brands；不是 ISO BMFF 則回傳空串列。

    ftyp box 佈局：[0:4] box size、[4:8] `ftyp`、[8:12] major brand、[12:16] minor version（非 brand）、
    [16:] 每 4 bytes 一個 compatible brand。box size 來自檔案內容不可信，一律夾在可讀範圍內。
    """
    if len(content) < 12 or content[4:8] != _FTYP_MARKER:
        return []
    declared_size = int.from_bytes(content[:4], "big")
    scan_end = min(declared_size if declared_size >= 12 else len(content), len(content), _FTYP_SCAN_LIMIT)
    # offset 12 是 minor version，不可當 brand
    compatible = [content[offset : offset + 4] for offset in range(16, scan_end - 3, 4)]
    return [content[8:12], *compatible]
