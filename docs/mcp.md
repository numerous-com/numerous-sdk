# Exposing an MCP Server from Your App

Numerous apps can expose a [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server over Streamable HTTP so AI agents can call tools backed by your app directly.

## 1. Enable `[mcp]` in `numerous.toml`

```toml
name = "Sales Analytics"
description = "Sales dashboard with MCP tools"
port = 8501

[docker]
dockerfile = "Dockerfile"
context = "."

[mcp]
enabled = true
path = "/mcp" # optional, defaults to "/mcp"
```

When deployed with `numerous deploy`, the CLI prints both your app URL and the MCP server URL reported by the platform for your deployment.

## 2. Read Verified User & Organization Identity in MCP Tools

On every MCP (or HTTP API) request, the Numerous proxy strips any client-supplied `X-Numerous-*` headers and `numerous_user_info` cookies and injects verified identity headers derived from the caller's token.

Use `numerous.mcp` to read that verified identity inside your MCP tools or FastAPI endpoints:

```python
from mcp.server.fastmcp import Context, FastMCP
from numerous.mcp import caller_from_fastmcp_context

mcp = FastMCP("sales-analytics", stateless_http=True, host="0.0.0.0", port=8501)


@mcp.tool()
def quarterly_revenue(quarter: str, ctx: Context) -> dict:
    """Return quarterly revenue scoped to the verified caller."""
    caller = caller_from_fastmcp_context(ctx)

    return {
        "quarter": quarter,
        "auth_type": caller.auth_type,
        "user_id": caller.user.id if caller.user else None,
        "organization_id": caller.organization_id,
    }
```

- When the caller authenticates with a **Personal Access Token** (`num_...`) or **OIDC user token**, `caller.is_user` is `True` and `caller.user` is a `numerous.session.User` (so `caller.user.collection` works identically to web sessions).
- When the caller authenticates with an **App API key** (`app_api_...`), `caller.is_api_key` is `True`, `caller.user` is `None`, and `caller.organization_id`, `caller.api_key_id`, and `caller.api_key_name` are populated.
- In FastAPI routes, use `numerous.frameworks.fastapi.get_caller(request)` to read verified caller identity directly from the incoming request.
