"""Start Clarity:  python run.py"""
import uvicorn

from app.config import Settings
from app.main import create_app

if __name__ == "__main__":
    settings = Settings.from_env()
    mode = "live AI service" if not settings.llm_is_demo else "DEMO MODE (no AI service configured)"
    research = "enabled" if settings.research_configured else "not configured"
    print(f"\n  Clarity  ->  http://{settings.host}:{settings.port}\n  AI: {mode}   Research: {research}\n")
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="info")
