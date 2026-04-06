from typing import Any


class AppExceptionError(Exception):
    """應用程式異常基類"""

    status_code: int = 400
    code: str = "GENERIC_ERROR"
    message: str = "發生未預期的錯誤"

    def __init__(
        self, message: str | None = None, status_code: int | None = None, code: str | None = None, data: Any = None
    ) -> None:
        self.message = message or self.message
        self.status_code = status_code or self.status_code
        self.code = code or self.code
        self.data = data
        super().__init__(self.message)

    def __str__(self) -> str:
        return f"[{self.code}] {self.status_code}: {self.message}"

    def __repr__(self) -> str:
        return self.__str__()
