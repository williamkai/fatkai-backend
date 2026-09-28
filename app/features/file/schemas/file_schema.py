from fastapi import File, UploadFile
from pydantic import Field

from app.shared.base_schema import AutoSchema


class FileUploadInput:
    """
    [依賴注入] 檔案上傳的 Form Data 結構
    FastAPI 中 multipart/form-data 建議透過 Depends 類別來封裝，保持 Router 乾淨
    """

    def __init__(
        self,
        file: UploadFile = File(..., description="要上傳的圖片檔案（最大 10 MB）"),
    ) -> None:
        self.file = file


class MediaUploadInput:
    """
    [依賴注入] 素材庫上傳的 Form Data 結構
    與 FileUploadInput 分開，是因為素材庫額外接受影片，OpenAPI 上的說明也不同
    """

    def __init__(
        self,
        file: UploadFile = File(..., description="要上傳的圖片或影片檔案"),
    ) -> None:
        self.file = file


class FileUploadResponse(AutoSchema):
    """檔案上傳成功後的回傳格式"""

    id: int = Field(..., description="檔案庫 ID")
    url: str = Field(..., description="對外公開的圖片網址 (前端用這個顯示)")
    # 所有上傳／替換路徑都經 _validate_original_filename，成功時必為非空字串
    filename: str = Field(..., description="原始檔名")
