#!/usr/bin/env python3
"""Combine resource subgraphs with an introspected NDC schema."""

import argparse
import copy
import json
import re
from pathlib import Path


GRAPHQL_TYPE_KEYS = {"typeName", "orderByExpressionType"}
GRAPHQL_ROOT_FIELD_KEYS = {"queryRootField", "subscriptionRootField"}


def pascal_case(name):
    words = [word for word in re.split(r"[^A-Za-z0-9]+", name) if word]
    if not words:
        raise ValueError(f"Cannot derive a GraphQL name from: {name}")
    return "".join(word[0].upper() + word[1:] for word in words)


def prefix_graphql_entities(value, root_prefix, type_prefix, in_graphql=False):
    if isinstance(value, list):
        return [
            prefix_graphql_entities(item, root_prefix, type_prefix, in_graphql)
            for item in value
        ]
    if not isinstance(value, dict):
        return value

    result = {}
    for key, child in value.items():
        child_in_graphql = in_graphql or key == "graphql"
        if in_graphql and key in GRAPHQL_TYPE_KEYS and isinstance(child, str):
            result[key] = type_prefix + child
        elif in_graphql and key in GRAPHQL_ROOT_FIELD_KEYS and isinstance(child, str):
            result[key] = root_prefix + child
        else:
            result[key] = prefix_graphql_entities(
                child, root_prefix, type_prefix, child_in_graphql
            )
    return result


def compile_subgraph(subgraph, connector):
    graphql = subgraph.get("graphql", {})
    scope = graphql.get("scope")
    if not isinstance(scope, str) or not re.fullmatch(r"[A-Za-z][_0-9A-Za-z]*", scope):
        raise ValueError(
            f"Subgraph {subgraph['name']} must declare a valid graphql.scope"
        )
    resource = subgraph["name"]
    root_prefix = f"{resource}__{scope}__"
    type_prefix = f"{pascal_case(resource)}__{pascal_case(scope)}__"
    objects = prefix_graphql_entities(
        copy.deepcopy(subgraph["objects"]), root_prefix, type_prefix
    )
    return {"name": subgraph["name"], "objects": [connector, *objects]}


def graphql_config():
    return {
        "kind": "GraphqlConfig",
        "version": "v1",
        "definition": {
            "query": {
                "rootOperationTypeName": "Query",
                "argumentsInput": {"fieldName": "args"},
                "limitInput": {"fieldName": "limit"},
                "offsetInput": {"fieldName": "offset"},
                "filterInput": {
                    "fieldName": "where",
                    "operatorNames": {
                        "and": "_and",
                        "or": "_or",
                        "not": "_not",
                        "isNull": "_is_null",
                    },
                },
                "orderByInput": {
                    "fieldName": "order_by",
                    "enumDirectionValues": {"asc": "asc", "desc": "desc"},
                    "enumTypeNames": [
                        {"directions": ["Asc", "Desc"], "typeName": "OrderDirection"}
                    ],
                },
            },
            "mutation": {"rootOperationTypeName": "Mutation"},
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--subgraphs", required=True, type=Path)
    parser.add_argument("--ndc-schema", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    subgraphs = json.loads(args.subgraphs.read_text())
    ndc_schema = json.loads(args.ndc_schema.read_text())
    connector = {
        "kind": "DataConnectorLink",
        "version": "v1",
        "definition": {
            "name": "db",
            "url": {"singleUrl": {"value": "http://connector:8080"}},
            "headers": {},
            "schema": {"version": "v0.2", **ndc_schema},
        },
    }

    compiled_subgraphs = [{"name": "globals", "objects": [graphql_config()]}]
    for subgraph in subgraphs:
        compiled_subgraphs.append(compile_subgraph(subgraph, connector))

    metadata = {
        "version": "v2",
        "subgraphs": compiled_subgraphs,
        "flags": {"require_graphql_config": True},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(metadata, indent=2) + "\n")
    print(f"Built Hasura metadata at {args.output}")


if __name__ == "__main__":
    main()
