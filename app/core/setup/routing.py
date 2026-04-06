from fastapi import FastAPI


def init_system_routes(app: FastAPI) -> None:
    """
    初始化系統級路由（如健康檢查、版本資訊等）
    """

    @app.get("/health", tags=["System"], include_in_schema=False)
    async def health_check() -> dict[str, str]:
        """
        Docker 健康檢查端點，不顯示在 Swagger 文件中
        """
        return {"status": "ok"}
