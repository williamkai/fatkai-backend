from typing import Any


class AppExceptionError(Exception):
    """
    所有應用程式錯誤的基類
    """

    status_code: int = 400
    code: str = "GENERIC_ERROR"
    message: str = "發生未預期的錯誤"
    data: Any | None = None

    def __init__(self, message: str = None, status_code: int = None, code: str = None, data: Any = None):
        super().__init__(message)
        if message:
            self.message = message
        if status_code:
            self.status_code = status_code
        if code:
            self.code = code
        if data:
            self.data = data

    def __str__(self):
        return f"[{self.code}] {self.status_code}: {self.message}"

    def __repr__(self):
        return self.__str__()
