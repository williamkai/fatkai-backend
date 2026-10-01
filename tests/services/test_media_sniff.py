# tests/services/test_media_sniff.py
"""影片 magic bytes 判定測試（brand 白名單與 EBML DocType 辨識）。"""

import pytest

from app.features.file.utils.media_sniff import sniff_media_mime, sniff_video_mime


def _ftyp(brand: bytes, *, box_size: int = 32) -> bytes:
    """組出一個 ISO BMFF 檔頭：[box size][ftyp][major brand]。"""
    return box_size.to_bytes(4, "big") + b"ftyp" + brand + b"\x00" * 16


def _ebml(doctype: bytes) -> bytes:
    """組出一個 EBML 檔頭；DocType 字串位於前段。"""
    return b"\x1a\x45\xdf\xa3" + b"\x00" * 8 + b"\x42\x82" + doctype + b"\x00" * 8


@pytest.mark.unit
@pytest.mark.parametrize("brand", [b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"dash"])
def test_sniff_video_given_mp4_brand_will_return_mp4(brand: bytes) -> None:
    assert sniff_video_mime(_ftyp(brand)) == "video/mp4"


@pytest.mark.unit
def test_sniff_video_given_compatible_brand_only_will_return_mp4() -> None:
    """major brand 不在白名單，但 compatible brands 含 mp4 時仍視為 mp4。"""
    content = (32).to_bytes(4, "big") + b"ftyp" + b"XXXX" + b"\x00\x00\x00\x00" + b"mp42" + b"\x00" * 8

    assert sniff_video_mime(content) == "video/mp4"


@pytest.mark.unit
@pytest.mark.parametrize("brand", [b"qt  ", b"3gp4", b"XXXX"])
def test_sniff_video_given_non_mp4_iso_container_will_return_none(brand: bytes) -> None:
    """mov 與 3gp 共用 ISO BMFF 容器；只認 ftyp 會誤判，必須靠 brand 白名單擋下。"""
    assert sniff_video_mime(_ftyp(brand)) is None


@pytest.mark.unit
def test_sniff_video_given_mp4_brand_only_in_minor_version_will_return_none() -> None:
    """L-085：offset 12 是 minor version，不是 brand，不可因此判成 mp4。"""
    content = (32).to_bytes(4, "big") + b"ftyp" + b"XXXX" + b"mp42" + b"\x00" * 16

    assert sniff_video_mime(content) is None


@pytest.mark.unit
def test_sniff_video_given_oversized_box_size_will_not_scan_past_content() -> None:
    """box size 來自檔案內容不可信；宣告成超大值也不能讓掃描越界。"""
    assert sniff_video_mime(_ftyp(b"qt  ", box_size=0xFFFFFFFF)) is None


@pytest.mark.unit
def test_sniff_video_given_webm_doctype_will_return_webm() -> None:
    assert sniff_video_mime(_ebml(b"webm")) == "video/webm"


@pytest.mark.unit
def test_sniff_video_given_matroska_doctype_will_return_none() -> None:
    """WebM 與 MKV 共用 EBML 開頭，必須讀 DocType 才分得出來。"""
    assert sniff_video_mime(_ebml(b"matroska")) is None


@pytest.mark.unit
@pytest.mark.parametrize("content", [b"", b"abc", b"not-a-media-file"])
def test_sniff_video_given_unrecognized_bytes_will_return_none(content: bytes) -> None:
    assert sniff_video_mime(content) is None


@pytest.mark.unit
def test_sniff_media_given_image_will_still_return_image_mime() -> None:
    """統一入口不能因為加了影片就漏掉既有的圖片判定。"""
    assert sniff_media_mime(b"\xff\xd8\xff\xe0\x00\x10JFIF") == "image/jpeg"


@pytest.mark.unit
def test_sniff_media_given_video_will_return_video_mime() -> None:
    assert sniff_media_mime(_ftyp(b"isom")) == "video/mp4"
