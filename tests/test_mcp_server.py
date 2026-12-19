"""Contract tests: the MCP server as an MCP client sees it (in-process transport)."""

import json

import pytest
from mcp import Client

from vigia.db import connect_readonly
from vigia.mcp_server import build_server

EXPECTED_TOOLS = {
    "find_parties",
    "search_processes",
    "get_process",
    "supplier_profile",
    "buyer_profile",
    "red_flag_scan",
    "dataset_summary",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def server(loaded_full, db_path):
    loaded_full.commit()
    return build_server(str(db_path))


def payload(result):
    assert not result.is_error, result
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_lists_expected_tools_with_schemas(server):
    async with Client(server) as client:
        listed = (await client.list_tools()).tools
    by_name = {t.name: t for t in listed}
    assert set(by_name) == EXPECTED_TOOLS
    for tool in listed:
        assert tool.description
        assert tool.annotations.read_only_hint is True
    limit = by_name["search_processes"].input_schema["properties"]["limit"]
    assert limit["maximum"] == 100 and limit["minimum"] == 1
    assert by_name["get_process"].input_schema["required"] == ["ocid"]


@pytest.mark.anyio
async def test_call_tools(server):
    async with Client(server) as client:
        found = payload(await client.call_tool("search_processes", {"single_bidder_only": True}))
        detail = payload(await client.call_tool("get_process", {"ocid": "ocds-test-0003"}))
        flags = payload(
            await client.call_tool("red_flag_scan", {"indicators": ["apparent_splitting"]})
        )
        supplier = payload(
            await client.call_tool("supplier_profile", {"party_id": "PE-RUC-20100000001"})
        )
        buyer = payload(await client.call_tool("buyer_profile", {"buyer_id": "PE-RUC-20000000001"}))
        stats = payload(await client.call_tool("dataset_summary", {}))
        parties = payload(await client.call_tool("find_parties", {"name": "Tres"}))
    assert found["total"] == 13  # 4 base (0001, 0003, 0004, 0005) + 9 minor contracts
    assert detail["procurement_method"] == "direct"
    assert flags["total"] == 3
    assert supplier["name"] == "Proveedor Ficticio Uno SAC"
    assert buyer["name"] == "Municipalidad Distrital Ejemplo A"
    assert stats["processes"] == 16
    assert parties["items"][0]["party_id"] == "PE-RUC-20100000003"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "name,args",
    [
        ("search_processes", {"limit": 1000}),
        ("get_process", {}),
        ("get_process", {"ocid": "missing"}),
        ("red_flag_scan", {"indicators": ["made_up"]}),
    ],
)
async def test_invalid_calls_return_errors(server, name, args):
    async with Client(server) as client:
        result = await client.call_tool(name, args)
    assert result.is_error


def test_readonly_connection_rejects_writes(loaded_full, db_path):
    loaded_full.commit()
    conn = connect_readonly(db_path)
    with pytest.raises(Exception, match="readonly"):
        conn.execute("DELETE FROM processes")
    conn.close()


def test_readonly_missing_db(tmp_path):
    with pytest.raises(FileNotFoundError):
        connect_readonly(tmp_path / "nope.db")
