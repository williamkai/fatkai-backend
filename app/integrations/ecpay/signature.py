"""綠界 CheckMacValue：以原始欄位字串計算及驗證 SHA256 簽章。"""

import hashlib
import hmac
from collections.abc import Mapping
from urllib.parse import quote_plus


def compute_check_mac_value(params: Mapping[str, str], *, hash_key: str, hash_iv: str) -> str:
    """重現 .NET HttpUtility.UrlEncode，包含空白與波浪號的特殊處理。"""
    names = sorted((name for name in params if name != "CheckMacValue"), key=str.lower)
    joined = "&".join(f"{name}={params[name]}" for name in names)
    raw = f"HashKey={hash_key}&{joined}&HashIV={hash_iv}"
    encoded = quote_plus(raw, safe="-_.!*()").replace("~", "%7e").lower()
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest().upper()


def verify_check_mac_value(params: Mapping[str, str], *, hash_key: str, hash_iv: str) -> bool:
    """以固定時間比較簽章；缺值或非預期字元都視為驗證失敗。"""
    signature = params.get("CheckMacValue")
    if not signature:
        return False
    expected = compute_check_mac_value(params, hash_key=hash_key, hash_iv=hash_iv)
    return hmac.compare_digest(signature.encode("utf-8"), expected.encode("ascii"))
