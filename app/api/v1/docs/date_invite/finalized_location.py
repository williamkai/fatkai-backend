from typing import Any, cast

from app.api.v1.docs.date_invite._shared import NOT_FOUND_RESPONSES

UPDATE_SUMMARY = "修正已定案地點的圖片"
UPDATE_DESC = """
僅 Host 可修正已定案任務的 `location_snapshot` 圖片，不修改個人地點庫。
請求只接受 `image_url` 與 `image_file_id`，其他欄位一律回 422。
兩欄皆可省略；省略保留舊值，`null` 清除該欄。
`image_url` 只接受含 host 的 http/https 網址（最多 2048 字元）；
指定非 null 的 `image_file_id` 時，會將該檔案的 URL 同步寫入快照的 `image_url`，供 Guest 顯示；
兩欄同時有值時以檔案 URL 為準。改用外部網址時應一併送 `image_file_id=null`。
`image_file_id` 須是自己的檔案或可引用的素材庫資產，否則回 404。

任務不存在、不屬於本人、已刪除或尚未定案，一律回 404 `RES_NOT_FOUND`。
舊任務若 `location_snapshot` 為 NULL，會先以目前 Location 建立快照，再套用圖片更新。
名稱、地址、備註、地圖連結及其他非圖片欄位維持原快照值。
成功回傳 `ResponseSchema[LocationRead]`，內容為更新後的完整地點快照；
Guest 下一次讀取的 `finalized_location.image_url` 會使用新快照。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], NOT_FOUND_RESPONSES)
