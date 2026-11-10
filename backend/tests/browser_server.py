"""Isolated production UI integration server; data disappears on shutdown."""
import os
import sys
import tempfile
from pathlib import Path
import uvicorn

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root/'backend'))
with tempfile.TemporaryDirectory(prefix='pi-life-browser-') as directory:
    os.environ.update(DATA_DIR=directory, FRONTEND_DIR=str(root/'frontend/dist'), OPENAI_API_KEY='', APP_TOKEN='')
    uvicorn.run('app.main:app', host='127.0.0.1', port=8012, log_level='warning')
