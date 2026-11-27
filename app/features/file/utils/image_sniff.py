"""依檔頭 magic bytes 判斷圖片 MIME（不信任 client Content-Type）。"""

from app.features.file.utils.iso_bmff import ftyp_brands

_IMAGE_JPEG = "image/jpeg"
_IMAGE_PNG = "image/png"
_IMAGE_GIF = "image/gif"
_IMAGE_WEBP = "image/webp"
_IMAGE_AVIF = "image/avif"

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_GIF87A = b"GIF87a"
_GIF89A = b"GIF89a"
# avif 為靜態圖、avis 為動圖；兩者 MIME 都是 image/avif。
# 有些編碼器的 major brand 是 mif1，avif 只出現在 compatible brands，所以檢查全部 brand。
_AVIF_BRANDS: frozenset[bytes] = frozenset({b"avif", b"avis"})


def sniff_image_mime(content: bytes) -> str | None:
    """依檔頭判斷圖片 MIME；無法辨識則 None。"""
    if len(content) < 3:
        return None

    if content[:3] == b"\xff\xd8\xff":
        return _IMAGE_JPEG

    if len(content) >= 8 and content[:8] == _PNG_SIGNATURE:
        return _IMAGE_PNG

    if len(content) >= 6 and content[:6] in (_GIF87A, _GIF89A):
        return _IMAGE_GIF

    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return _IMAGE_WEBP

    return _IMAGE_AVIF if any(brand in _AVIF_BRANDS for brand in ftyp_brands(content)) else None
