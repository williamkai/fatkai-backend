# Backward compatible re-export
from app.shared.base_repo import BaseRepository, save_to_db
__all__ = ["BaseRepository", "save_to_db"]
