"""Settings, all overridable through environment variables."""
import os
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
DB_PATH = Path(os.getenv("DB_PATH", "var/ops.db"))
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
MODEL = os.getenv("MODEL", "qwen3:4b-instruct")

NUM_CTX = int(os.getenv("NUM_CTX", "8192"))  # context window requested from Ollama
NUM_PREDICT = 400  # longest reply, in tokens
OVERHEAD = 1400  # tool schemas (about 1,000) plus the chat template
PROMPT_BUDGET = NUM_CTX - NUM_PREDICT - OVERHEAD  # what is left for messages
MAX_STEPS = 6  # model calls allowed per user message
