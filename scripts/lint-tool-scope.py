#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Offline manifest lint, not proof of effective provider permissions."""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
COOKBOOKS_DIR = ROOT / "managed-agent-cookbooks"
READ = {"read", "grep"}
READ_GLOB = READ | {"glob"}
# Exact role paths, not just basenames or a denylist of dangerous names.
# Parent endpoint placeholders are retained as unresolved template configuration;
# neither those declarations nor this lint establish provider isolation.
ROLES = {}
for cookbook, roles in {
    "diligence-grid": {"doc-reader": READ, "extractor": READ, "normalizer": READ, "grid-writer": {"read", "write"}},
    "docket-watcher": {"docket-reader": READ, "deadline-mapper": READ, "tracker-writer": {"read", "write", "edit"}},
    "launch-radar": {"tracker-reader": READ, "risk-classifier": READ, "memo-writer": {"read", "write", "edit"}},
    "reg-monitor": {"feed-reader": READ | {"web_fetch"}, "materiality-filter": READ_GLOB, "digest-writer": {"read", "write", "edit"}},
    "renewal-watcher": {"repo-reader": READ, "deadline-calculator": READ_GLOB, "alert-writer": {"read", "write", "edit"}},
}.items():
    ROLES[f"{cookbook}/agent.yaml"] = READ_GLOB
    ROLES.update({f"{cookbook}/subagents/{name}.yaml": allowed for name, allowed in roles.items()})
MCP_READERS = {
    "diligence-grid/subagents/doc-reader.yaml": {"box", "gdrive", "imanage"},
    "renewal-watcher/subagents/repo-reader.yaml": {"ironclad", "gdrive", "imanage"},
    "docket-watcher/subagents/docket-reader.yaml": {"trellis", "courtlistener"},
    "launch-radar/subagents/tracker-reader.yaml": {"linear", "atlassian", "asana"},
}
PARENT_ENDPOINTS = {
    "diligence-grid/agent.yaml": {"box", "gdrive", "imanage", "definely"},
    "docket-watcher/agent.yaml": {"trellis", "courtlistener", "gdrive"},
    "launch-radar/agent.yaml": {"linear", "atlassian", "asana", "gdrive"},
    "reg-monitor/agent.yaml": {"gdrive"},
    "renewal-watcher/agent.yaml": {"ironclad", "gdrive", "imanage", "docusign"},
}
FEED_CONFIG = {"allowed_hosts": ["federalregister.gov", "*.sec.gov", "*.gpo.gov", "*.regulations.gov", "*.europa.eu", "*.gov.uk"],
               "max_redirects": 2, "block_private_networks": True}


class UniqueLoader(yaml.SafeLoader):
    pass


def _mapping(loader, node):
    out = {}
    for k, v in node.value:
        key = loader.construct_object(k)
        if type(key) is not str or key in out:
            raise ValueError("invalid or duplicate key")
        out[key] = loader.construct_object(v)
    return out


UniqueLoader.add_constructor("tag:yaml.org,2002:map", _mapping)


def _lint_one(path: Path, role: str | None = None) -> list[str]:
    errs = []
    role = role if role is not None else path.relative_to(COOKBOOKS_DIR).as_posix()
    allowed = ROLES.get(role)
    if allowed is None:
        return [f"{path}: unknown manifest role"]
    try:
        raw = path.read_bytes()
        if len(raw) > 256 * 1024:
            raise ValueError("manifest too large")
        if any(isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken, yaml.tokens.TagToken, yaml.tokens.DirectiveToken)) for token in yaml.scan(raw)):
            raise ValueError("unsupported YAML feature")
        doc = yaml.load(raw, Loader=UniqueLoader)
    except (OSError, UnicodeError, ValueError, yaml.YAMLError, RecursionError):
        return [f"{path}: invalid manifest"]
    if type(doc) is not dict or type(doc.get("tools")) is not list:
        return [f"{path}: missing or invalid tools"]
    seen_sets = set()
    seen_servers = set()
    for entry in doc["tools"]:
        if type(entry) is not dict or type(entry.get("type")) is not str:
            errs.append(f"{path}: invalid toolset")
            continue
        ttype = entry["type"]
        default = entry.get("default_config")
        if type(default) is not dict or set(default) != {"enabled"} or default["enabled"] is not False:
            errs.append(f"{path}: toolset must explicitly default to disabled")
        if ttype == "mcp_toolset":
            name = entry.get("mcp_server_name")
            if (type(name) is not str or name not in MCP_READERS.get(role, set()) or name in seen_sets
                    or set(entry) - {"type", "mcp_server_name", "default_config"}):
                errs.append(f"{path}: unreviewed MCP grant or declaration")
            else:
                seen_sets.add(name)
                seen_servers.add(name)
            continue
        if ttype != "agent_toolset_20260401" or ttype in seen_sets or set(entry) - {"type", "default_config", "configs"}:
            errs.append(f"{path}: unknown or duplicate local toolset")
            continue
        seen_sets.add(ttype)
        configs = entry.get("configs")
        if type(configs) is not list:
            errs.append(f"{path}: invalid tool configs")
            continue
        seen = set()
        for cfg in configs:
            if type(cfg) is not dict or type(cfg.get("name")) is not str or type(cfg.get("enabled")) is not bool:
                errs.append(f"{path}: invalid explicit tool grant")
                continue
            name = cfg["name"]
            if name in seen or name not in allowed or set(cfg) - {"name", "enabled", "config"}:
                errs.append(f"{path}: unknown or duplicate tool grant")
            seen.add(name)
            if name == "web_fetch":
                if cfg.get("config") != FEED_CONFIG or type(cfg.get("config", {}).get("max_redirects")) is not int or cfg.get("config", {}).get("block_private_networks") is not True:
                    errs.append(f"{path}: unreviewed feed network scope")
            elif "config" in cfg:
                errs.append(f"{path}: unreviewed tool configuration")
    if "agent_toolset_20260401" not in seen_sets:
        errs.append(f"{path}: missing explicit local toolset")
    allowed_servers = PARENT_ENDPOINTS.get(role, seen_servers)
    servers = doc.get("mcp_servers", [])
    names = set()
    if type(servers) is not list:
        errs.append(f"{path}: invalid MCP declarations")
    else:
        for server in servers:
            if (type(server) is not dict or set(server) != {"type", "name", "url"}
                    or server.get("type") != "url" or type(server.get("name")) is not str
                    or server["name"] not in allowed_servers or server["name"] in names
                    or server.get("url") != "${" + server["name"].upper() + "_MCP_URL}"):
                errs.append(f"{path}: unreviewed MCP server declaration")
            else:
                names.add(server["name"])
    if role in MCP_READERS and names != seen_servers:
        errs.append(f"{path}: inconsistent disabled MCP declarations")
    return errs


def main() -> int:
    parents = sorted(COOKBOOKS_DIR.glob("*/agent.yaml"))
    workers = sorted(COOKBOOKS_DIR.glob("*/subagents/*.yaml"))
    if {p.relative_to(COOKBOOKS_DIR).as_posix() for p in parents + workers} != set(ROLES):
        print("tool-scope lint: expected five orchestrators and sixteen workers", file=sys.stderr)
        return 1
    errors = [error for path in parents + workers for error in _lint_one(path)]
    if errors:
        print("tool-scope lint FAILED:\n" + "\n".join(errors), file=sys.stderr)
        return 1
    print(f"{len(parents) + len(workers)} manifests passed offline declaration checks; runtime scope unverified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
