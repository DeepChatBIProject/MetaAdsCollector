from dotenv import load_dotenv
import uvicorn
import os
from pathlib import Path

from meta_ads_collector_mcp.service import Service
from meta_ads_collector_mcp.server import create_server
from meta_ads_collector_mcp.config import configure_logs

load_dotenv()

configure_logs()

host = os.getenv("MCP_HOST", "127.0.0.1")
port = int(os.getenv("MCP_PORT", 8025))
data_dir = os.getenv("METAADS_MCP_DATA_DIR", str(Path.home() / ".meta-ads-collector-mcp"))
concurrency = int(os.getenv("MAC_MAX_CONCURRENCY", 2))

service = Service(data_dir, concurrency)
server = create_server(service)
app = server.streamable_http_app()

uvicorn.run(app, host=host, port=port)