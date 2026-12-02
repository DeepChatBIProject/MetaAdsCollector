FROM python:3.10-slim
WORKDIR /app

RUN apt update && apt install -y --no-install-recommends libssl-dev git \
    && rm -rf /var/lib/apt/lists/*

COPY . .
# 本次：stealth + mcp
RUN pip install --no-cache-dir ".[stealth,mcp]"

ENV PYTHONUNBUFFERED=1
ENV TZ=Asia/Shanghai

# MCP入口
CMD ["python", "-m", "mcp.server"]