"""依檔頭 magic bytes 判斷影片 MIME，並提供圖片＋影片的統一判定入口。

影片沒有圖片那種「開頭固定幾個 bytes」的乾淨簽章，兩種容器各自要多做一步：

- MP4 家族是 ISO BMFF，`ftyp` 出現在 offset 4，真正的格式由其後的 brand 決定。`.mov`
  (QuickTime) 與 `.mp4` 共用同一個容器，只認 `ftyp` 會把 mov 誤判成 mp4，所以必須比對 brand 白名單。
- WebM 與 MKV 共用 EBML 容器，開頭是同一組 magic bytes，必須再往下讀 DocType 才分得出來。
"""

from app.features.file.utils.image_sniff import sniff_image_mime

_VIDEO_MP4 = "video/mp4"
_VIDEO_WEBM = "video/webm"

_FTYP_MARKER = b"ftyp"
_EBML_SIGNATURE = b"\x1a\x45\xdf\xa3"
_WEBM_DOCTYPE = b"webm"

# ISO BMFF brand 白名單。`qt  `(QuickTime)、`3gp*`(3GPP) 用同一個容器但不是 mp4，故不列入。
_MP4_BRANDS: frozenset[bytes] = frozenset(
    {
        b"isom",
        b"iso2",
        b"iso4",
        b"iso5",
        b"iso6",
        b"iso8",
        b"mp41",
        b"mp42",
        b"mmp4",
        b"avc1",
        b"dash",
        b"M4V ",
    }
)

# ftyp box 的理論長度不固定，但 brand 清單極短；掃描範圍設上限避免被偽造的 box size 帶著跑
_FTYP_SCAN_LIMIT = 64
# DocType 位於 EBML header 前段，掃這個範圍足以涵蓋所有常見編碼器的輸出
_EBML_SCAN_LIMIT = 64


def sniff_video_mime(content: bytes) -> str | None:
    """依檔頭判斷影片 MIME；無法辨識或不在支援清單則回傳 None。"""
    if len(content) >= 12 and content[4:8] == _FTYP_MARKER and _has_mp4_brand(content):
        return _VIDEO_MP4

    if len(content) >= 4 and content[:4] == _EBML_SIGNATURE and _WEBM_DOCTYPE in content[:_EBML_SCAN_LIMIT]:
        return _VIDEO_WEBM

    return None


def sniff_media_mime(content: bytes) -> str | None:
    """圖片與影片的統一判定入口；兩者都無法辨識則回傳 None。"""
    return sniff_image_mime(content) or sniff_video_mime(content)


def _has_mp4_brand(content: bytes) -> bool:
    """比對 ftyp box 的 major brand 與 compatible brands，任一命中白名單即視為 mp4。

    ftyp box 佈局：[0:4] box size、[4:8] `ftyp`、[8:12] major brand、[12:16] minor version（非 brand）、
    [16:] 每 4 bytes 一個 compatible brand。有些編碼器的 major brand 是 mp4 家族以外的值，卻把 mp4 brand 放進
    compatible brands，所以兩邊都要看。box size 來自檔案內容不可信，一律夾在可讀範圍內。
    """
    declared_size = int.from_bytes(content[:4], "big")
    scan_end = min(declared_size if declared_size >= 12 else len(content), len(content), _FTYP_SCAN_LIMIT)

    if content[8:12] in _MP4_BRANDS:
        return True
    # offset 12 是 minor version，不可當 brand 比對（L-085）
    return any(content[offset : offset + 4] in _MP4_BRANDS for offset in range(16, scan_end - 3, 4))
