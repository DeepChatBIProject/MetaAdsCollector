from dotenv import load_dotenv
import uvicorn
import os
from pathlib import Path

from meta_ads_collector_mcp.service import Service
from meta_ads_collector_mcp.server import create_server
from meta_ads_collector_mcp.config import configure_logs

load_dotenv()

# 本地VPN代理配置 端口7897
proxy = "http://127.0.0.1:7897"
os.environ["HTTP_PROXY"] = proxy
os.environ["HTTPS_PROXY"] = proxy
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

configure_logs()

host = os.getenv("MCP_HOST", "127.0.0.1")
port = int(os.getenv("MCP_PORT", 8025))
data_dir = os.getenv("METAADS_MCP_DATA_DIR", str(Path.home() / ".meta-ads-collector-mcp"))
concurrency = int(os.getenv("MAC_MAX_CONCURRENCY", 2))

service = Service(data_dir, concurrency)
server = create_server(service)
app = server.sse_app()

uvicorn.run(app, host=host, port=port)