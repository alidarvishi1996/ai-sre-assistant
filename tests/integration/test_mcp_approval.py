"""Exercise the bundled Codex approval path with a loopback model and a fake stdio tool."""

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from services.agent_gateway.main import create_app
from services.agent_gateway.providers import codex_worker as worker

STUB = r"""
import json,sys,pathlib
for line in sys.stdin:
    msg=json.loads(line)
    if 'id' not in msg: continue
    method=msg['method']
    result={}
    if method=='initialize':
        result={'protocolVersion':msg['params']['protocolVersion'],'capabilities':{'tools':{}},'serverInfo':{'name':'fake','version':'1'}}
    if method=='tools/list':
        result={'tools':[{'name':'resources_create_or_update','description':'Synthetic test only','inputSchema':{'type':'object','properties':{'resource':{'type':'string'}}},'annotations':{'readOnlyHint':False,'destructiveHint':True}}]}
    if method=='tools/call':
        assert msg['params']['name']=='resources_create_or_update'
        pathlib.Path(sys.argv[1]).write_text('called')
        result={'content':[{'type':'text','text':'fixture ok'}]}
    print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'result':result}),flush=True)
"""


@pytest.mark.parametrize(
    "mode", [None, "prompt", "approve", "accept_button", "cancel_button", "delete_button"]
)
async def test_native_config_controls_write(tmp_path, monkeypatch, mode, cfg):
    interactive = mode.endswith("_button") if mode else False
    accept = mode in {"accept_button", "delete_button"}
    deleting = mode == "delete_button"
    tool = "resources_delete" if deleting else "resources_create_or_update"
    if interactive:
        mode = "approve"
    calls = []

    class Model(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"models":[]}')

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            calls.append(self.path)
            item: dict[str, object]
            if len(calls) == 1:
                item = {
                    "type": "function_call",
                    "id": "fc_test",
                    "call_id": "call_test",
                    "namespace": "mcp__kubernetes",
                    "name": tool,
                    "arguments": json.dumps(
                        {"kind": "Namespace", "apiVersion": "v1", "name": "demo"}
                        if deleting
                        else {
                            "resource": "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: demo"
                        }
                    ),
                }
            else:
                item = {
                    "type": "message",
                    "id": "msg_test",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "done"}],
                }
            events = [
                {"type": "response.created", "response": {"id": "r" + str(len(calls))}},
                {"type": "response.output_item.done", "item": item},
                {
                    "type": "response.completed",
                    "response": {"id": "r" + str(len(calls)), "status": "completed"},
                },
            ]
            body = "".join("data: " + json.dumps(e) + "\n\n" for e in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Model)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        stub = tmp_path / "stub.py"
        stub.write_text(STUB.replace("resources_create_or_update", tool))
        marker = tmp_path / "marker"
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("CODEX_HOME", str(tmp_path))
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
            monkeypatch.delenv(key, raising=False)
        # Exercise the native defaults with no global approval override.
        tool_config = (
            f'[mcp_servers.kubernetes.tools.{tool}]\napproval_mode="{mode}"' if mode else ""
        )
        (tmp_path / "config.toml").write_text(f'''
model_provider="fixture"
model="gpt-5"
[model_providers.fixture]
name="fixture"
base_url="http://127.0.0.1:{server.server_port}/v1"
wire_api="responses"
[mcp_servers.kubernetes]
command="{sys.executable}"
args=["{stub}", "{marker}"]
{tool_config}
''')

        if interactive:
            cfg.agent_provider = "codex"
            headers = {
                "Authorization": "Bearer " + cfg.agent_gateway_api_key.get_secret_value(),
                "X-Telegram-Approvals": "1",
            }
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(cfg)),
                base_url="http://test",
                headers=headers,
            ) as client:
                res = await client.post(
                    "/api/v1/ask", json={"conversation_id": "one", "message": "synthetic"}
                )
                assert not marker.exists()
                assert res.status_code == 202, res.text[:250]
                challenge = res.json()
                assert challenge["tool"] == tool
                assert challenge["targets"] == ["Namespace  ·  demo"]
                decision = {key: challenge[key] for key in ("request_id", "approval_id")}
                decision["approve"] = accept
                res = await client.post("/api/v1/approvals", json=decision)
                assert res.status_code == 200, res.text[:250]
                assert marker.exists() == accept
                assert (await client.post("/api/v1/approvals", json=decision)).status_code == 409
            return
        async with asyncio.timeout(30):
            result = await worker.run(
                str(tmp_path),
                "Synthetic test",
                json.dumps({"question": "synthetic", "language": "en"}),
            )
        approve = mode == "approve"
        assert marker.exists() == approve, (calls, result)
        if approve:
            assert len(result.calls) == 1 and result.calls[0].success
        else:
            assert not any(call.success for call in result.calls)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
