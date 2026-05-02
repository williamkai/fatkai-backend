import uvicorn

from app.core.config import settings
from app.core.factory import create_app

app = create_app()

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app", host=settings.SERVER.host, port=settings.SERVER.port, reload=(settings.MODE == "development")
    )
