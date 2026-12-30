"""Discover managed projects without running package code on the host."""
import ast
import json
import re
from pathlib import PurePosixPath

from .configured_catalog import load_yaml, unique
from .connections import NAME, declaration


STANDARD_PACKAGE = {"local": "{{ env_var('DATAPATH_DBT_PACKAGES_ROOT') }}/datapath_browse"}


def mapping(resource, file, checked):
    text = declaration(resource, file, checked)
    try:
        value = json.loads(text, object_pairs_hook=unique) if text.lstrip().startswith('{"') else load_yaml(text)
        json.dumps(value, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(f"Invalid dbt YAML in {file}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Expected a mapping in {file}")
    return value


def validate_options(options):
    if not isinstance(options, dict):
        raise ValueError("Expected nested dbt configuration")
    for key, value in options.items():
        if not isinstance(key, str):
            raise ValueError("Invalid dbt configuration key")
        option = key.removeprefix("+")
        if option in {"schema", "database", "fast"}:
            raise ValueError(f"Datapath controls dbt {option}")
        if option in {"enabled", "quote_columns", "full_refresh"}:
            valid = isinstance(value, bool)
        elif option == "materialized":
            valid = value in ("table", "view", "ephemeral", "incremental", "datapath_table")
        elif option in {"alias", "delimiter"}:
            valid = isinstance(value, str) and bool(value)
        elif option == "tags":
            valid = isinstance(value, str) or (isinstance(value, list) and all(isinstance(t, str) for t in value))
        elif option == "column_types":
            valid = isinstance(value, dict) and all(isinstance(t, str) for t in value.values())
        elif not key.startswith("+") and isinstance(value, dict):
            validate_options(value)
            continue
        else:
            valid = False
        if not valid:
            raise ValueError(f"Invalid dbt configuration: {key}")


def project_config(resource, key, checked):
    config = {"name": key, "version": "1.0.0", "config-version": 2, "profile": "datapath_duckdb"}
    if (resource / "dbt/dbt_project.yml").exists():
        supplied = mapping(resource, "dbt/dbt_project.yml", checked)
        allowed = set(config) | {"model-paths", "seed-paths", "macro-paths", "models", "seeds", "vars"}
        if set(supplied) - allowed:
            raise ValueError("Unsupported dbt_project.yml settings")
        config.update(supplied)
    if (not isinstance(config["name"], str) or not NAME.fullmatch(config["name"])
            or config["config-version"] != 2 or config["profile"] != "datapath_duckdb"
            or not isinstance(config["version"], str) or not config["version"].strip()
            or not isinstance(config.get("vars", {}), dict)):
        raise ValueError("Invalid dbt project identity, version or DuckDB profile")
    for kind in ("models", "seeds"):
        validate_options(config.get(kind, {}))
    # Bound inserts keep DuckDB external file access disabled during seeding.
    config.setdefault("seeds", {})["+fast"] = False
    for kind in ("model", "seed", "macro"):
        paths = config.get(kind + "-paths", [kind + "s"])
        if (not isinstance(paths, list) or not paths or any(
                not isinstance(path, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", path)
                or set(PurePosixPath(path).parts) & {"dbt_packages", "logs", "target"} for path in paths)):
            raise ValueError(f"Invalid dbt {kind} paths")
    if "macros" not in config.get("macro-paths", ["macros"]):
        config["macro-paths"].append("macros")
    return config


def project_enabled(config, kind, path):
    options = config.get(kind, {})
    active = True
    for part in (config["name"], *path.with_suffix("").parts, None):
        active = options.get("+enabled", options.get("enabled", active))
        options = options.get(part, {})
        if not isinstance(options, dict):
            break
    return active


def inline_enabled(sql, active):
    # Inspect literal config arguments only. Never evaluate Jinja on the host.
    sql = re.sub(r"{#.*?#}", "", sql, flags=re.S)
    for block in re.findall(r"{{-?\s*(config\s*\(.*?\))\s*-?}}", sql, re.S):
        if "enabled" not in block:
            continue
        try:
            call = ast.parse(block, mode="eval").body
        except SyntaxError as exc:
            raise ValueError("Expected literal dbt enabled configuration") from exc
        if not isinstance(call, ast.Call):
            raise ValueError("Invalid dbt config call")
        values = [kw.value for kw in call.keywords if kw.arg == "enabled"]
        for arg in call.args:
            if isinstance(arg, ast.Dict):
                values.extend(v for k, v in zip(arg.keys, arg.values)
                              if isinstance(k, ast.Constant) and k.value == "enabled")
        for value in values:
            literal = ast.unparse(value).lower()
            if literal not in ("true", "false"):
                raise ValueError("Expected a literal boolean for dbt enabled")
            active = literal == "true"
    return active


def node_files(root, directory, ignore):
    # dbt filters the basename and matches ignore rules from the project root.
    for file in (root / directory).rglob("*"):
        if not file.is_file() or file.name.startswith((".", "#", "~")):
            continue
        if not ignore or not ignore.match_file(file.relative_to(root)):
            yield file


def property_flags(resource, paths, checked, ignore):
    flags = {}
    for directory in paths:
        for file in node_files(resource / "dbt", directory, ignore):
            if file.suffix.lower() not in {".yaml", ".yml"}:
                continue
            properties = mapping(resource, file.relative_to(resource), checked)
            for kind in ("models", "seeds"):
                entries = properties.get(kind, [])
                if not isinstance(entries, list):
                    raise ValueError(f"Invalid dbt {kind} in {file.name}")
                for item in entries:
                    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                        raise ValueError(f"Invalid dbt node in {file.name}")
                    options = item.get("config", {})
                    if not isinstance(options, dict) or {"schema", "database", "fast"} & options.keys():
                        raise ValueError(f"Invalid dbt node config in {file.name}")
                    if "enabled" in options:
                        if not isinstance(options["enabled"], bool):
                            raise ValueError("Expected a literal boolean for dbt enabled")
                        flags[kind, item["name"]] = options["enabled"]
    return flags


def managed_project(resource, index, checked=None):
    """Return a project for deployable inputs. dbt resolves the final node graph."""
    root = resource / "dbt"
    if root.is_symlink() or any(item.is_symlink() for item in root.rglob("*")):
        raise ValueError("Resource dbt files cannot be symbolic links")
    if root.exists() and not root.is_dir():
        raise ValueError("Expected dbt directory")
    config = project_config(resource, index["id"], checked)
    paths = {kind: config.get(kind + "-paths", [kind + "s"]) for kind in ("model", "seed")}
    ignore = None
    if (root / ".dbtignore").is_file():
        try:
            import pathspec
        except ImportError as exc:
            raise ValueError("Reading .dbtignore requires pathspec in the compiler") from exc
        ignore = pathspec.PathSpec.from_lines("gitwildmatch", (root / ".dbtignore").read_text().splitlines())
    sources = set(paths["model"] + paths["seed"] + config.get("macro-paths", ["macros"]))
    sources.update(("snapshots", "analyses", "tests", "functions"))
    flags = property_flags(resource, sorted(sources), checked, ignore)
    active = set()
    for kind, suffix in (("model", ".sql"), ("seed", ".csv")):
        for directory in paths[kind]:
            base = root / directory
            for file in node_files(root, directory, ignore):
                path = file.relative_to(base)
                if kind == "model" and file.suffix.lower() == ".py":
                    raise ValueError("Resource dbt models must be SQL")
                if file.suffix.lower() != suffix:
                    continue
                include = project_enabled(config, kind + "s", path)
                include = flags.get((kind + "s", file.stem), include)
                if checked is not None:
                    checked.add(file)
                if kind == "model":
                    sql = file.read_text(encoding="utf-8")
                    if not sql.strip():
                        raise ValueError(f"Empty dbt model: {path}")
                    include = inline_enabled(sql, include)
                if include:
                    active.add(kind)
    if index.get("dataTypes") and "model" not in active:
        raise ValueError("Form journals require active dbt models")
    if index.get("restConnections") and not active:
        raise ValueError("REST mounts require an active dbt model or seed")
    if not active:
        return None
    packages = []
    if (root / "packages.yml").exists():
        spec = mapping(resource, "dbt/packages.yml", checked)
        packages = spec.get("packages")
        if set(spec) != {"packages"} or not isinstance(packages, list):
            raise ValueError("Invalid dbt packages.yml")
    if STANDARD_PACKAGE not in packages:
        packages.append(STANDARD_PACKAGE)
    return config, packages
