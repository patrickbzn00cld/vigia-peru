"""MCP server ``mcp-ocds-peru``: exposes the Vigía query tools to any MCP client.

Run with ``vigia-mcp`` (stdio). The database path comes from ``VIGIA_DB``
(default ``data/vigia.db``) and is opened read-only.
"""

from __future__ import annotations

import os
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from vigia import tools
from vigia.db import connect_readonly

INSTRUCTIONS = (
    "Query Peru's public procurement data (OECE/SEACE, OCDS standard). "
    "Always cite process ids (ocid) for every figure. Risk indicators are signals for "
    "human review, never evidence of wrongdoing: do not describe them as corruption or fraud."
)
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

Limit = Annotated[int, Field(ge=1, le=tools.MAX_LIMIT, description="Page size")]
Offset = Annotated[int, Field(ge=0, description="Items to skip (use next_offset)")]


def build_server(db_path: str | None = None) -> MCPServer:
    path = db_path or os.environ.get("VIGIA_DB", "data/vigia.db")
    server = MCPServer("mcp-ocds-peru", instructions=INSTRUCTIONS, version="0.2.0")

    def run(fn, *args, **kwargs) -> dict[str, Any]:
        conn = connect_readonly(path)
        try:
            return fn(conn, *args, **kwargs)
        finally:
            conn.close()

    @server.tool(annotations=READ_ONLY)
    def find_parties(
        name: Annotated[str, Field(description="Part of a name or RUC, case-insensitive")],
        role: Annotated[str | None, Field(description="e.g. buyer, supplier, tenderer")] = None,
        limit: Limit = tools.DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        """Find buyers or suppliers by name or RUC. Use it to get the party_id for other tools."""
        return run(tools.find_parties, name, role=role, limit=limit)

    @server.tool(annotations=READ_ONLY)
    def search_processes(
        text: Annotated[str | None, Field(description="Substring of the process title")] = None,
        buyer_id: Annotated[str | None, Field(description="Buyer party id")] = None,
        supplier_id: Annotated[str | None, Field(description="Awarded supplier party id")] = None,
        procurement_method: Annotated[
            str | None, Field(description="OCDS method: open, selective, limited, direct")
        ] = None,
        main_category: Annotated[str | None, Field(description="goods, services or works")] = None,
        min_tender_value: Annotated[float | None, Field(ge=0)] = None,
        max_tender_value: Annotated[float | None, Field(ge=0)] = None,
        single_bidder_only: bool = False,
        limit: Limit = tools.DEFAULT_LIMIT,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Search contracting processes with filters. Returns total, items and next_offset."""
        return run(
            tools.search_processes,
            text=text,
            buyer_id=buyer_id,
            supplier_id=supplier_id,
            procurement_method=procurement_method,
            main_category=main_category,
            min_tender_value=min_tender_value,
            max_tender_value=max_tender_value,
            single_bidder_only=single_bidder_only,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=READ_ONLY)
    def get_process(ocid: Annotated[str, Field(description="OCDS process id")]) -> dict[str, Any]:
        """Full detail of one process: parties, awards, suppliers, contracts, risk indicators."""
        return run(tools.get_process, ocid)

    @server.tool(annotations=READ_ONLY)
    def supplier_profile(
        party_id: Annotated[str, Field(description="Supplier party id")],
    ) -> dict[str, Any]:
        """Awards won by a supplier, broken down by buyer, plus risk-indicator counts."""
        return run(tools.supplier_profile, party_id)

    @server.tool(annotations=READ_ONLY)
    def buyer_profile(
        buyer_id: Annotated[str, Field(description="Buyer party id")],
    ) -> dict[str, Any]:
        """How concentrated a buyer's awards are across suppliers (share of the top supplier)."""
        return run(tools.buyer_profile, buyer_id)

    @server.tool(annotations=READ_ONLY)
    def red_flag_scan(
        indicators: Annotated[
            list[str] | None,
            Field(description=f"Subset of: {', '.join(tools.red_flags.INDICATORS)}"),
        ] = None,
        buyer_id: Annotated[str | None, Field(description="Only this buyer")] = None,
        limit: Limit = tools.DEFAULT_LIMIT,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Deterministic procurement risk indicators (signals for review, not accusations)."""
        return run(
            tools.red_flag_scan,
            indicators=indicators,
            buyer_id=buyer_id,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=READ_ONLY)
    def dataset_summary() -> dict[str, Any]:
        """Headline numbers of the loaded dataset: counts, amounts, missing-field rates."""
        return run(tools.dataset_summary)

    return server


def main() -> None:  # pragma: no cover - exercised through stdio by MCP clients
    build_server().run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
