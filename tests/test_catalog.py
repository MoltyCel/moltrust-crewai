"""Runs "crewai tool publish --public" up to the upload and checks what would be sent.

The command is CrewAI's own, from the installed version. Login and upload are
replaced, so nothing leaves the machine. Needs uv, as the command does.
"""
import base64
import io
import pathlib
import re
import tarfile

import crewai_cli.command
import httpx
from click.testing import CliRunner
from crewai.tools import BaseTool
from crewai_cli.cli import tool_publish
from crewai_cli.plus_api import PlusAPI
from crewai_cli.tools.main import ToolCommand

import moltrust_crewai

ROOT = pathlib.Path(__file__).parent.parent


def test_the_catalog_gets_one_tool_and_the_published_source(monkeypatch):
    sent = []

    def record(self, **payload):
        sent.append(payload)
        return httpx.Response(200, json={"handle": payload["handle"]})

    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(crewai_cli.command, "get_auth_token", lambda *a, **k: "not-a-token")
    monkeypatch.setattr(ToolCommand, "login", lambda self: None)
    monkeypatch.setattr(PlusAPI, "publish_tool", record)

    result = CliRunner().invoke(tool_publish, ["--public", "--force"])
    assert result.exit_code == 0, result.output
    (payload,) = sent

    assert payload["handle"] == "moltrust-crewai"
    assert payload["is_public"] is True
    assert payload["version"] == moltrust_crewai.__version__
    assert payload["description"]
    assert payload["available_exports"] == [{"name": "MolTrustCheckTool"}]

    (tool,) = payload["tools_metadata"]
    assert tool["name"] == "MolTrustCheckTool"
    assert tool["module"] == "moltrust_crewai.tool"
    assert tool["humanized_name"] == "Check agent trust"
    assert "MolTrust registry" in tool["description"]
    assert list(tool["run_params_schema"]["properties"]) == ["agent_did"]
    # CrewAI lists its own BaseTool settings here too.
    settings = set(tool["init_params_schema"]["properties"]) - set(BaseTool.model_fields) - {"tool_type"}
    assert settings == {"min_score"}
    assert [(e["name"], e["required"]) for e in tool["env_vars"]] == [("MOLTRUST_API_KEY", False)]

    archive = tarfile.open(fileobj=io.BytesIO(base64.b64decode(payload["encoded_file"].split(",", 1)[1])))
    names = [re.sub(r"^[^/]+/", "", name) for name in archive.getnames()]
    for path in (ROOT / "src").rglob("*.py"):
        assert path.relative_to(ROOT).as_posix() in names
    print(result.output)
    print("\n".join(sorted(names)))
