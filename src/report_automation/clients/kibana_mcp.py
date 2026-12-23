"""Minimal Kibana (Elastic Agent Builder) MCP client for ES|QL, adapted from HoneyComb_Investigator.

Logs in through the browser on first use; tokens are shared with that project in
~/.error_analysis/oauth_kibana/<env>, so an existing login is reused and refreshed.
"""

import asyncio
import json
import os
import sys
import webbrowser
from contextlib import AsyncExitStack
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)

_BASE = "https://dsg-observability-{}.kb.eastus.azure.elastic.cloud/s/dsg-org/api/agent_builder/mcp"
# Pre-registered OAuth clients (same as VS Code's MCP config); they only allow the loopback redirect below.
ENVIRONMENTS = {
    "np": (_BASE.format("np-bb204a"), "o-pIi5UXQZKLLa4pMlrUjg"),
    "qa": (_BASE.format("qa-cc7585"), "zjQm58rvSnWNj2C3CDqUdw"),
    "prod": (_BASE.format("p-ddbfc7"), "lALs4eykR06ozhdJtDlwVw"),
}
CALLBACK_PORT = 33418


class KibanaToolError(RuntimeError):
    pass


class FileTokenStorage:
    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def _read(self, name):
        try:
            return json.loads((self._dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write(self, name, payload):
        self._dir.mkdir(parents=True, exist_ok=True)
        temp = self._dir / (name + ".tmp")
        temp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temp, self._dir / name)

    async def get_tokens(self):
        data = self._read("tokens.json")
        return OAuthToken.model_validate(data) if data else None

    async def set_tokens(self, tokens):
        self._write("tokens.json", tokens.model_dump(mode="json"))

    async def get_client_info(self):
        data = self._read("client.json")
        return OAuthClientInformationFull.model_validate(data) if data else None

    async def set_client_info(self, info):
        self._write("client.json", info.model_dump(mode="json"))


class LoopbackCallback:
    """Opens the browser for login and waits for the single OAuth redirect on 127.0.0.1."""

    def __init__(self, port=CALLBACK_PORT, timeout=180.0):
        self._port, self._timeout = port, timeout
        self._server = None
        self._result = None

    @property
    def redirect_uri(self):
        return f"http://127.0.0.1:{self._port}/"

    async def _start(self):
        if self._server is None:
            self._result = asyncio.get_running_loop().create_future()
            self._server = await asyncio.start_server(self._handle, host="127.0.0.1", port=self._port)

    async def redirect_handler(self, url):
        await self._start()
        print("Opening your browser to log in to Kibana...", file=sys.stderr)
        if not webbrowser.open(url):
            print(f"Open this URL manually:\n{url}", file=sys.stderr)

    async def callback_handler(self):
        await self._start()
        try:
            return await asyncio.wait_for(asyncio.shield(self._result), self._timeout)
        finally:
            await self.close()

    async def close(self):
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle(self, reader, writer):
        status, body = "404 Not Found", "Not found."
        try:
            line = (await asyncio.wait_for(reader.readline(), 5.0)).decode("ascii", "replace").split(" ")
            if len(line) == 3 and line[0] == "GET" and urlsplit(line[1]).path == "/":
                params = parse_qs(urlsplit(line[1]).query)
                code = params.get("code", [""])[0]
                if code and not self._result.done():
                    self._result.set_result(AuthorizationCodeResult(
                        code=code, state=params.get("state", [None])[0], iss=params.get("iss", [None])[0]))
                    status, body = "200 OK", "Login completed. You may close this window."
                elif "error" in params and not self._result.done():
                    self._result.set_exception(RuntimeError(f"Kibana login denied: {params['error'][0][:100]}"))
                    status, body = "400 Bad Request", "Login denied."
        except TimeoutError:
            pass
        finally:
            payload = body.encode()
            writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nContent-Length: {len(payload)}\r\n"
                         "Connection: close\r\n\r\n".encode() + payload)
            try:
                await writer.drain()
            except OSError:
                pass
            writer.close()


class KibanaMcpClient:
    def __init__(self, environment="prod", timeout=120.0):
        self._env, self._timeout = environment, timeout
        self._stack = None
        self._session = None

    async def __aenter__(self):
        url, client_id = ENVIRONMENTS[self._env]
        callback = LoopbackCallback()
        metadata = OAuthClientMetadata(
            client_name="error-analysis-kibana",
            redirect_uris=[callback.redirect_uri],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            application_type="native",
        )
        storage = FileTokenStorage(Path("~/.error_analysis/oauth_kibana").expanduser() / self._env)
        await storage.set_client_info(
            OAuthClientInformationFull(client_id=client_id, **metadata.model_dump(exclude_none=True)))
        provider = OAuthClientProvider(
            server_url=url, client_metadata=metadata, storage=storage,
            redirect_handler=callback.redirect_handler, callback_handler=callback.callback_handler)
        stack = AsyncExitStack()
        try:
            stack.push_async_callback(callback.close)
            http = await stack.enter_async_context(httpx2.AsyncClient(
                auth=provider, timeout=httpx2.Timeout(self._timeout, connect=30.0), follow_redirects=True))
            streams = await stack.enter_async_context(
                streamable_http_client(url, http_client=http, terminate_on_close=True))
            session = await stack.enter_async_context(ClientSession(streams[0], streams[1]))
            await session.initialize()
        except BaseException:
            await stack.aclose()
            raise
        self._stack, self._session = stack, session
        return self

    async def __aexit__(self, *exc):
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            await stack.aclose()

    async def esql(self, query):
        """Run an ES|QL query; one dict per row keyed by column name."""
        result = await self._session.call_tool("platform_core_execute_esql", {"query": query})
        text = "".join(getattr(block, "text", "") for block in result.content)
        if result.is_error:
            raise KibanaToolError(f"ES|QL failed: {text[:500]}")
        for item in json.loads(text).get("results", []):
            if item.get("type") == "esql_results":
                names = [c["name"] for c in item["data"]["columns"]]
                return [dict(zip(names, row)) for row in item["data"]["values"]]
        raise KibanaToolError("ES|QL response had no esql_results block")
