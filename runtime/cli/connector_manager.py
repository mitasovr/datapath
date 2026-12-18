"""Owner-only installation. Build at final paths and atomically activate verified venvs."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

from connectors import BUNDLED, NAME, PACKAGE, ROOT, VERSION, registry, source_name, unique


def register(commands):
    group = commands.add_parser("connectors", help="Manage trusted Python Airbyte sources")
    actions = group.add_subparsers(dest="action", required=True)
    for action in ("list", "install", "apply"):
        cmd = actions.add_parser(action)
        cmd.add_argument("--instance", required=True)
        cmd.add_argument("--json", action="store_true", dest="json_output")
        if action == "install":
            cmd.add_argument("name")
            inputs = cmd.add_mutually_exclusive_group()
            inputs.add_argument("--package", help="Trusted PyPI distribution")
            inputs.add_argument("--wheel", type=Path, help="Trusted local wheel")
            cmd.add_argument("--version")
            cmd.add_argument("--entrypoint", help="Airbyte console script (defaults to source ID)")
        if action == "apply":
            cmd.add_argument("file", type=Path, help="Trusted JSON declarations to install or update")
        if action != "list":
            cmd.add_argument("--python", default=shutil.which("python3.12") or sys.executable)


def declaration(name, spec):
    source_name({"type": name})
    if not isinstance(spec, dict) or set(spec) - {"provider","package","version","entrypoint"}:
        raise ValueError(f"Invalid connector declaration: {name}")
    provider = spec.get("provider")
    if name in BUNDLED:
        if spec != {"provider":"bundled"}:
            raise ValueError(f"{name} is reserved for its bundled package")
        package = BUNDLED[name]
        return dict(provider=provider, package=package["package"], version=package["version"], entrypoint=name)
    if provider != "pypi":
        raise ValueError("Expected a PyPI package or a known bundled connector")
    result = dict(provider=provider, package=spec.get("package",name),
                  version=spec.get("version"), entrypoint=spec.get("entrypoint",name))
    for key, pattern in (("package",PACKAGE), ("version",VERSION), ("entrypoint",NAME)):
        if not isinstance(result[key], str) or not pattern.fullmatch(result[key]):
            raise ValueError(f"Supply a valid {key} for {name}")
    return result


def run_command(args, **kwargs):
    try:
        return subprocess.run(args, check=True, text=True, timeout=kwargs.pop("timeout", 600), **kwargs)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Connector installation failed during {args[-1]}") from exc


def build(env, spec, python, wheel=None):
    run_command([python, "-I", "-m", "venv", str(env)], stdout=sys.stderr)
    interpreter = env / "bin/python"
    with tempfile.TemporaryDirectory(prefix="datapath-install-") as tmp:
        if spec["provider"] == "bundled":
            folder = ROOT / BUNDLED[spec["entrypoint"]]["directory"]
            target = shutil.copytree(folder, Path(tmp)/"source", ignore=shutil.ignore_patterns(
                "__pycache__", "build", "*.egg-info"))
        elif wheel:
            target = wheel.resolve(strict=True)
        else:
            target = spec["package"] + "==" + spec["version"]
        run_command([interpreter, "-I", "-m", "pip", "--disable-pip-version-check", "install", str(target)],
                    cwd=tmp, stdout=sys.stderr)
        run_command([interpreter, "-I", "-m", "pip", "check"], cwd=tmp, stdout=sys.stderr)
        # Verify ownership: a transitive dependency must not supply the entry point.
        verify = """import importlib.metadata as m,sys
dist=m.distribution(sys.argv[1])
if dist.version != sys.argv[2] or not any(e.group=='console_scripts' and e.name==sys.argv[3] for e in dist.entry_points):
    sys.exit('Installed version or console script does not match the declaration')
"""
        run_command([interpreter, "-I", "-c", verify, spec["package"], spec["version"], spec["entrypoint"]], cwd=tmp)
        executable = env / "bin" / spec["entrypoint"]
        if executable.resolve() != executable or not executable.is_file():
            raise ValueError("Expected a regular venv console script")
        result = run_command([executable, "spec"], cwd=tmp, capture_output=True, timeout=60,
                             env={"HOME":tmp, "TMPDIR":tmp, "PATH":str(env/"bin")+os.pathsep+os.defpath,
                                  "DO_NOT_TRACK":"1", "AIRBYTE_OFFLINE_MODE":"1"})
        specs = []
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            msg = json.loads(line)
            if isinstance(msg, dict) and msg.get("type") == "SPEC":
                specs.append(msg.get("spec"))
        if len(specs) != 1 or not isinstance(specs[0], dict) or not isinstance(specs[0].get("connectionSpecification"), dict):
            raise ValueError("Connector did not return an Airbyte SPEC")


def activate(state, declarations, python, wheel=None):
    state.mkdir(parents=True, exist_ok=True)
    base = state / "connectors"
    base.mkdir(mode=0o700, exist_ok=True)
    if base.is_symlink():
        raise ValueError("Expected a local connector directory")
    with (state / "connectors.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        entries = registry(state)
        created = []
        temp = state / ("." + uuid.uuid4().hex)
        try:
            for name, spec in declarations.items():
                current = entries.get(name)
                if (not wheel and current and all(current[k] == v for k,v in spec.items())
                        and (base/current["environment"]/"bin"/spec["entrypoint"]).is_file()):
                    continue
                env = base / uuid.uuid4().hex
                env.mkdir(mode=0o700)
                created.append(env)
                build(env, spec, python, wheel)
                entries[name] = {**spec, "environment":env.name}
            with temp.open("x") as out:
                json.dump(entries, out, indent=2, sort_keys=True)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, state/"connectors.json")
        except Exception:
            for env in created:
                shutil.rmtree(env, ignore_errors=True)
            raise
        finally:
            temp.unlink(missing_ok=True)
        return entries


def run(args, state):
    if args.action == "list":
        entries = registry(state)
    else:
        wheel = getattr(args, "wheel", None)
        if args.action == "apply":
            requested = json.loads(args.file.read_text(), object_pairs_hook=unique)
            if not isinstance(requested,dict) or not requested:
                raise ValueError("Expected a nonempty object mapping source IDs to declarations")
            specs = {name:declaration(name, spec) for name,spec in requested.items()}
        else:
            name = args.name
            raw = {"provider":"bundled"}
            if wheel:
                parts = wheel.name.split("-")
                if len(parts) < 5 or wheel.suffix != ".whl" or args.version:
                    raise ValueError("Expected a versioned Python wheel")
                raw = {"provider":"pypi","package":parts[0],"version":parts[1]}
            elif args.package or args.version:
                raw = {"provider":"pypi","package":args.package or name,"version":args.version}
            if args.entrypoint:
                raw["entrypoint"] = args.entrypoint
            spec = declaration(name,raw)
            if wheel:
                spec["provider"] = "wheel"
            specs = {name:spec}
        entries = activate(state.resolve(),specs,args.python,wheel)
    if args.json_output:
        print(json.dumps(entries, indent=2, sort_keys=True))
    else:
        for name, item in sorted(entries.items()):
            print(f"{name}  {item['package']}=={item['version']}  {item['provider']}")
