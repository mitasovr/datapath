#!/usr/bin/env python3
"""Register a GraphQL table provider in a project's table browser composition."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re


TEMPLATE = Path("resources/table_browser")
COMPOSITION = Path("compositions/table_browser")


def read(path):
    return json.loads(path.read_text())


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def field_mapping(value):
    source, separator, target = value.partition("=")
    if not source or not separator or not target:
        raise argparse.ArgumentTypeError("Use NAME=VALUE with non-empty names.")
    return source, target


def render(template, providers):
    index = read(template / "index.json")
    routes_path = index["routing"]["file"]
    routes = read(template / routes_path)
    home_id = index["entrypoint"]["interface"]
    home_path = next(item["file"] for item in index["interfaces"] if item["id"] == home_id)
    home = read(template / home_path)
    catalog = read(template / "templates/catalog.json")
    view = read(template / "templates/view.json")
    document = (template / "templates/physical.graphql").read_text()
    if index["id"] != "table_browser" or index.get("queries") or routes["root"]["children"]:
        raise ValueError("The template must be a provider-free table_browser resource.")

    output = {}
    catalog_ids = []
    queries = index.setdefault("queries", [])
    for provider, settings in providers.items():
        at_root = settings.get("routeAtRoot", False)
        query_prefix = "" if at_root else f"{provider}__"
        route_id = "browse" if at_root else f"browse_{provider}"
        browse_path = ":table" if at_root else f"sources/{provider}/:table"
        view_id = "main" if at_root else f"main_{provider}"
        query_id = f"{query_prefix}physical"
        document_path = f"graphql/{provider}.graphql"
        output[document_path] = document.replace("BROWSER_GRAPHQL_PREFIX", settings["graphqlPrefix"]).replace(
            "BROWSER_TABLE_BOOL_EXP", settings["tableBoolExp"]
        )
        queries.append({
            "id": query_id,
            "file": document_path,
            "smokeVariables": {"where": {"kind": {"_eq": "table"}}},
        })

        provider_view = deepcopy(view)
        props = provider_view["elements"][view["root"]]["props"]
        props["browseRoute"] = route_id
        if query_prefix:
            props["queryPrefix"] = query_prefix
        for setting in ("tableAliases", "recordKeyColumns"):
            if setting in settings:
                props[setting] = settings[setting]
        view_path = f"ui/providers/{provider}.json"
        output[view_path] = encode(provider_view)
        index["interfaces"].append({"id": view_id, "file": view_path})
        routes["root"]["children"].append({"id": route_id, "path": browse_path, "interface": view_id})

        branch = deepcopy(catalog["elements"])
        branch[catalog["root"]]["props"]["label"] = settings["label"]
        for element_id, element in branch.items():
            props = element["props"]
            if element["type"] == "Query":
                props["queryId"] = query_id
            action = props.get("action")
            if action and action["type"] == "navigate":
                action["to"]["route"] = route_id
            element["children"] = [f"{query_prefix}{child}" for child in element["children"]]
            home["elements"][f"{query_prefix}{element_id}"] = element
        catalog_ids.append(f"{query_prefix}{catalog['root']}")

    home["elements"][home["root"]]["children"][:0] = catalog_ids
    return {
        **output,
        "index.json": encode(index),
        routes_path: encode(routes),
        home_path: encode(home),
        "providers.json": encode(providers),
    }


def register(project, template, provider, label, prefix, table_bool_exp, *, route_at_root=None,
             table_aliases=None, record_key_columns=None):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", provider):
        raise ValueError("Provider ID must be a lowercase identifier.")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*__", prefix):
        raise ValueError("GraphQL prefix must be a GraphQL identifier ending in __.")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", table_bool_exp):
        raise ValueError("Supply the provider's fully scoped GraphQL table filter type.")

    manifest_path = project / "project.json"
    manifest = read(manifest_path)
    composition = project / COMPOSITION
    providers_path = composition / "providers.json"
    providers = read(providers_path) if providers_path.is_file() else {}
    settings = providers.setdefault(provider, {})
    settings.update(label=label, graphqlPrefix=prefix, tableBoolExp=table_bool_exp)
    for name, value in (("routeAtRoot", route_at_root), ("tableAliases", table_aliases),
                        ("recordKeyColumns", record_key_columns)):
        if value is not None:
            settings[name] = value
    if sum(bool(item.get("routeAtRoot")) for item in providers.values()) > 1:
        raise ValueError("Only one provider can use the browser's root table route.")

    browser_path = COMPOSITION.as_posix()
    existing = next((item for item in manifest["resources"]
                     if (project / item["path"]).resolve() in {template.resolve(), composition.resolve()}), None)
    if existing is None:
        if any(item["prefix"] == "tables" for item in manifest["resources"]):
            raise ValueError("The project already uses the tables resource prefix.")
        manifest["resources"].append({"path": browser_path, "prefix": "tables"})
    else:
        existing["path"] = browser_path

    for relative, content in render(template, providers).items():
        target = composition / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    manifest_path.write_text(encode(manifest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path, help="directory containing project.json")
    parser.add_argument("--template", type=Path, help="browser resource directory; defaults to resources/table_browser in the project")
    parser.add_argument("--provider", required=True, help="provider ID used in /tables/sources/<provider>/<table>")
    parser.add_argument("--label", required=True, help="catalog disclosure label visible in the browser")
    parser.add_argument("--graphql-prefix", required=True, help="compiled GraphQL model prefix ending in __")
    parser.add_argument("--table-bool-exp", required=True, help="compiled GraphQL input type for browse_table")
    parser.add_argument("--route-at-root", action=argparse.BooleanOptionalAction, default=None,
                        help="mount this provider at /tables/<table> for existing table URLs")
    parser.add_argument("--table-alias", action="append", type=field_mapping, metavar="OLD_TABLE=PHYSICAL_TABLE")
    parser.add_argument("--record-key-column", action="append", type=field_mapping, metavar="TABLE=COLUMN",
                        help="resolve incoming record links through this physical column")
    args = parser.parse_args()
    try:
        register(args.project, args.template or args.project / TEMPLATE, args.provider, args.label,
                 args.graphql_prefix, args.table_bool_exp, route_at_root=args.route_at_root,
                 table_aliases=dict(args.table_alias) if args.table_alias else None,
                 record_key_columns=dict(args.record_key_column) if args.record_key_column else None)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
