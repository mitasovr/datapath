#!/usr/bin/env python3
"""Compile project resources into one deterministic runtime input tree."""

import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path


IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read JSON file {path}: {error}") from error


def resolve_inside(root: Path, relative: str) -> Path:
    resolved = (root / relative).resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"Path escapes resource directory: {relative}")
    if not resolved.is_file():
        raise ValueError(f"Resource file does not exist: {resolved}")
    return resolved


def require_identifier(value: str, label: str):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} must match {IDENTIFIER.pattern}: {value!r}")


def find_entry(entries, entry_id, kind, resource_id):
    for entry in entries:
        if entry.get("id") == entry_id and isinstance(entry.get("file"), str):
            return entry
    raise ValueError(f"Resource {resource_id} references unknown {kind}: {entry_id}")


def compile_frontend_resource(resource_directory: Path, index):
    resource_id = index["id"]
    interfaces = index.get("interfaces", [])
    queries = index.get("queries", [])
    visualizations = index.get("visualizations", [])
    entrypoint = index.get("entrypoint", {})
    interface_entry = find_entry(
        interfaces, entrypoint.get("interface"), "interface", resource_id
    )
    compiled_queries = {}
    for entry in queries:
        query_id = entry.get("id")
        require_identifier(query_id, "Query id")
        compiled_queries[query_id] = {
            "id": query_id,
            "document": resolve_inside(resource_directory, entry["file"]).read_text(),
        }

    compiled_visualizations = {}
    for entry in visualizations:
        visualization_id = entry.get("id")
        require_identifier(visualization_id, "Visualization id")
        declaration_path = resolve_inside(resource_directory, entry["file"])
        declaration = read_json(declaration_path)
        if declaration.get("id") != visualization_id:
            raise ValueError(
                f"Visualization id mismatch in resource {resource_id}: {visualization_id}"
            )
        query_id = declaration.get("data", {}).get("queryId")
        if query_id not in compiled_queries:
            raise ValueError(
                f"Visualization {visualization_id} references unknown query {query_id}"
            )
        spec_reference = declaration.get("spec", {}).get("$file")
        if not isinstance(spec_reference, str):
            raise ValueError(f"Visualization {visualization_id} requires spec.$file")
        compiled = dict(declaration)
        compiled["spec"] = read_json(resolve_inside(declaration_path.parent, spec_reference))
        compiled_visualizations[visualization_id] = compiled

    return {
        "id": resource_id,
        "interface": read_json(resolve_inside(resource_directory, interface_entry["file"])),
        "queries": compiled_queries,
        "visualizations": compiled_visualizations,
    }


def compile_project(project_directory: Path, output_directory: Path):
    project_directory = project_directory.resolve()
    manifest = read_json(project_directory / "project.json")
    if manifest.get("version") != 1 or not isinstance(manifest.get("resources"), list):
        raise ValueError("project.json must use version 1 and declare a resources array")

    plugins = {}
    connections = {}
    subgraphs = {}
    sql_files = []
    resource_index = []
    frontend_resources = []
    resource_ids = set()

    for resource_ref in manifest["resources"]:
        if not isinstance(resource_ref, dict) or not isinstance(resource_ref.get("path"), str):
            raise ValueError("Each project resource must contain a path")
        resource_directory = (project_directory / resource_ref["path"]).resolve()
        if resource_directory != project_directory and project_directory not in resource_directory.parents:
            raise ValueError(f"Resource path escapes project directory: {resource_ref['path']}")
        index = read_json(resource_directory / "index.json")
        resource_id = index.get("id")
        require_identifier(resource_id, "Resource id")
        if resource_id in resource_ids:
            raise ValueError(f"Duplicate resource id across projects: {resource_id}")
        resource_ids.add(resource_id)
        resource_index.append({"id": resource_id, "path": resource_ref["path"]})
        if index.get("interfaces"):
            frontend_resources.append(compile_frontend_resource(resource_directory, index))

        steampipe_path = index.get("steampipe")
        if steampipe_path:
            declaration = read_json(resolve_inside(resource_directory, steampipe_path))
            if declaration.get("version") != 1 or not isinstance(declaration.get("plugins"), list):
                raise ValueError(f"Invalid Steampipe declaration in resource {resource_id}")
            for plugin in declaration["plugins"]:
                plugin_id = plugin.get("id")
                require_identifier(plugin_id, "Steampipe plugin id")
                source = plugin.get("source")
                version = plugin.get("version")
                if not isinstance(source, str) or not isinstance(version, str):
                    raise ValueError(f"Plugin {plugin_id} requires source and version")
                identity = {"id": plugin_id, "source": source, "version": version}
                if plugin_id in plugins and plugins[plugin_id] != identity:
                    raise ValueError(f"Conflicting declarations for Steampipe plugin {plugin_id}")
                plugins[plugin_id] = identity
                for connection in plugin.get("connections", []):
                    name = connection.get("name")
                    require_identifier(name, "Steampipe connection name")
                    compiled_connection = {
                        "name": name,
                        "plugin": f"{plugin_id}@{version}",
                        "config": connection.get("config", {}),
                    }
                    if name in connections and connections[name] != compiled_connection:
                        raise ValueError(f"Conflicting Steampipe connection {name}")
                    connections[name] = compiled_connection

        for relative_sql in index.get("sql", []):
            sql_files.append((resource_id, resolve_inside(resource_directory, relative_sql)))

        hasura_path = index.get("hasura")
        if hasura_path:
            subgraph = read_json(resolve_inside(resource_directory, hasura_path))
            name = subgraph.get("name")
            require_identifier(name, "Hasura subgraph name")
            if not isinstance(subgraph.get("objects"), list):
                raise ValueError(f"Hasura subgraph {name} must contain an objects array")
            if name in subgraphs:
                raise ValueError(f"Duplicate Hasura subgraph name: {name}")
            subgraphs[name] = subgraph

    if not plugins:
        raise ValueError("The project does not declare any Steampipe plugins")
    if not subgraphs:
        raise ValueError("The project does not declare any Hasura subgraphs")

    if output_directory.exists():
        shutil.rmtree(output_directory)
    steampipe_output = output_directory / "steampipe"
    hasura_output = output_directory / "hasura"
    frontend_output = output_directory / "frontend"
    steampipe_output.mkdir(parents=True)
    hasura_output.mkdir(parents=True)
    (frontend_output / "resources").mkdir(parents=True)

    install_specs = []
    for plugin in sorted(plugins.values(), key=lambda item: item["id"]):
        short_name = plugin["source"].rsplit("/", 1)[-1]
        install_specs.append(f"{short_name}@{plugin['version']}")
    (steampipe_output / "plugins.txt").write_text("\n".join(install_specs) + "\n")
    (steampipe_output / "connections.json").write_text(
        json.dumps(sorted(connections.values(), key=lambda item: item["name"]), indent=2) + "\n"
    )
    (steampipe_output / "ready-schemas.txt").write_text(
        "\n".join(sorted(connections)) + "\n"
    )

    with (steampipe_output / "bootstrap.sql").open("w") as target:
        target.write("set client_min_messages = warning;\n")
        for resource_id, sql_path in sql_files:
            target.write(f"\n-- Resource: {resource_id}; source: {sql_path.name}\n")
            target.write(sql_path.read_text().rstrip() + "\n")

    (hasura_output / "subgraphs.json").write_text(
        json.dumps([subgraphs[name] for name in sorted(subgraphs)], indent=2) + "\n"
    )
    sorted_frontend = sorted(frontend_resources, key=lambda item: item["id"])
    for resource in sorted_frontend:
        (frontend_output / "resources" / f"{resource['id']}.json").write_text(
            json.dumps(resource, indent=2) + "\n"
        )
    (frontend_output / "index.json").write_text(
        json.dumps(
            {
                "defaultResource": sorted_frontend[0]["id"] if sorted_frontend else None,
                "resources": [
                    {"id": resource["id"], "file": f"resources/{resource['id']}.json"}
                    for resource in sorted_frontend
                ],
            },
            indent=2,
        )
        + "\n"
    )
    (output_directory / "resources.json").write_text(json.dumps(resource_index, indent=2) + "\n")


def compile_projects(project_directories: list[Path], output_directory: Path):
    projects = [path.resolve() for path in project_directories]
    if not projects:
        raise ValueError("At least one project is required")
    with tempfile.TemporaryDirectory(prefix="datapath-sources-") as temporary:
        aggregate = Path(temporary) / ".datapath"
        aggregate.mkdir()
        resources = []
        project_ids = set()
        for project in projects:
            manifest = read_json(project / "project.json")
            project_id = manifest.get("id")
            if not isinstance(project_id, str) or not project_id:
                raise ValueError(f"Project has no valid id: {project}")
            if project_id in project_ids:
                raise ValueError(f"Duplicate project id across sources: {project_id}")
            project_ids.add(project_id)
            for position, resource_ref in enumerate(manifest.get("resources", [])):
                if not isinstance(resource_ref, dict) or not isinstance(resource_ref.get("path"), str):
                    raise ValueError(f"Invalid resource entry in project {project_id}")
                source = (project / resource_ref["path"]).resolve()
                if source != project and project not in source.parents:
                    raise ValueError(f"Resource path escapes project {project_id}: {resource_ref['path']}")
                destination = aggregate / "resources" / project_id / str(position)
                shutil.copytree(source, destination)
                resources.append({"path": str(destination.relative_to(aggregate))})
        (aggregate / "project.json").write_text(
            json.dumps({"version": 1, "id": "runtime_snapshot", "resources": resources}, indent=2)
            + "\n"
        )
        candidate = output_directory.parent / f".{output_directory.name}.candidate"
        backup = output_directory.parent / f".{output_directory.name}.previous"
        shutil.rmtree(candidate, ignore_errors=True)
        shutil.rmtree(backup, ignore_errors=True)
        compile_project(aggregate, candidate)
        if output_directory.exists():
            output_directory.replace(backup)
        try:
            candidate.replace(output_directory)
        except Exception:
            if backup.exists() and not output_directory.exists():
                backup.replace(output_directory)
            raise
        shutil.rmtree(backup, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, type=Path, action="append")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    compile_projects(args.project, args.output)
    print(f"Compiled {len(args.project)} project source(s) into {args.output}")


if __name__ == "__main__":
    main()
