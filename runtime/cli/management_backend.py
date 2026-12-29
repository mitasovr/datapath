"""Activate releases on the selected instance with recoverable database snapshots."""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys

import manage
from resource_package import Problem


def require_healthy(store):
    result = subprocess.run([
        sys.executable, str(Path(__file__).with_name("datapath.py")),
        "status", "--instance", store.instance, "--json",
    ], capture_output=True, text=True, timeout=30)
    status = json.loads(result.stdout) if not result.returncode else {}
    if (status.get("state") != "running" or not status.get("endpoint_healthy")
            or status.get("workDir") != str(store.state.parent.parent)
            or status.get("endpoint") != store.base_url):
        raise Problem(409, "Instance must be healthy and match this listener")


@contextmanager
def activation(store, source, candidate, roots):
    require_healthy(store)
    try:
        with manage.activate_application(store.state, source, candidate, roots, probe=store.probe):
            yield
    except manage.RecoveryError as exc:
        raise Problem(503, str(exc)) from exc
    except RuntimeError as exc:
        raise Problem(500, "Activation failed. Previous revision restored") from exc
