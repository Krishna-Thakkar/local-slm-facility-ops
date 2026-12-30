"""HTTP API."""
import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import config, context
from app.agent import Agent
from app.data import FacilityData
from app.llm import ModelUnavailable, Ollama
from app.sops import SopLibrary
from app.store import Store
from app.tools import SCHEMAS, Toolbox

log = logging.getLogger("uvicorn.error")


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=2000)


def create_app(llm=None, db_path=config.DB_PATH, data_dir=config.DATA_DIR) -> FastAPI:
    llm = llm or Ollama()
    store = Store(db_path)
    agent = Agent(llm, Toolbox(FacilityData(data_dir), SopLibrary(data_dir), store), store)
    one_at_a_time = threading.Lock()  # a CPU model gains nothing from parallel requests

    def warm_up():
        for _ in range(60):
            try:
                llm.load()
                # Ollama caches the fixed start of the prompt, so the first real question is faster.
                llm.chat(context.fit([], [context.user_message("Hello", None)],
                                     config.PROMPT_BUDGET), SCHEMAS)
                return
            except ModelUnavailable as error:
                log.warning("Model not ready yet: %s", error)
                time.sleep(5)

    @asynccontextmanager
    async def lifespan(_):
        threading.Thread(target=warm_up, daemon=True).start()
        yield

    app = FastAPI(title="GIFT City Ops Assistant", lifespan=lifespan)

    @app.post("/chat")
    def chat(request: ChatRequest):
        with one_at_a_time:
            try:
                return agent.ask(request.session_id, request.message)
            except ModelUnavailable as error:
                raise HTTPException(503, str(error))

    @app.get("/work-orders")
    def work_orders():
        return store.work_orders()

    @app.get("/health")
    def health():
        status = llm.status()
        body = {"status": "ok" if status["loaded"] else "model not ready",
                "model": config.MODEL, "model_loaded": status["loaded"],
                "model_downloaded": status["downloaded"], "model_server": status["server"]}
        return JSONResponse(body, 200 if status["loaded"] else 503)

    return app
