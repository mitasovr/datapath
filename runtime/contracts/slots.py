"""Static slot membership and diagnostics for one resolved application."""

from bisect import bisect_left
from collections import deque
from difflib import get_close_matches


class ApplicationSlots:
    def __init__(self, root, manifests):
        self.registry = {}
        self.parents = {root: None}
        self.roles = {}
        # Both catalog and deployment inputs use the same shortest dependency
        # paths. The membership lists carry no display order.
        pending = deque([root])
        while pending:
            owner = pending.popleft()
            manifest = manifests[owner]
            for dependency in sorted(manifest.get("dependencies", {})):
                if dependency not in self.parents:
                    self.parents[dependency] = owner
                    pending.append(dependency)
            slots = manifest.get("ui", {}).get("slots", {})
            if slots:
                self.roles[owner] = slots
            for role, members in (("hosts", "hosts"), ("provides", "providers")):
                for name in slots.get(role, []):
                    slot = self.registry.setdefault(name, {"hosts": [], "providers": []})
                    slot[members].append(owner)

    def path(self, owner):
        parts = []
        while owner is not None:
            parts.append(owner)
            owner = self.parents[owner]
        return " -> ".join(reversed(parts))

    def warnings(self):
        # Approximate suggestions only. Bound the work on large or unusually
        # long names without limiting declarations or changing exact matching.
        hosted = sorted(name for name, slot in self.registry.items() if slot["hosts"] and len(name) <= 128)
        for name, slot in self.registry.items():
            if slot["hosts"]:
                continue
            providers = slot["providers"]
            paths = ", ".join(map(self.path, providers))
            message = f"No host for slot {name!r} provided by {paths}."
            pos = bisect_left(hosted, name)
            nearby = hosted[max(0, pos - 4):pos + 4]
            matches = get_close_matches(name, nearby) if len(name) <= 128 else []
            if matches:
                message += " Similar hosted names: " + ", ".join(map(repr, matches))
            yield {"code": "DP108", "resource": providers[0], "message": message}
        for owner, cycle in self.cycles():
            yield {"code": "DP109", "resource": owner, "message": f"Possible slot cycle: {cycle}"}

    def cycles(self):
        # Iterative DFS. Expand each provider list once, but check every host
        # against providers on its current ancestry, including self-matches.
        pending = {name: iter(slot["providers"]) for name, slot in self.registry.items()}
        visited = set()
        providers = {name: [] for name in self.registry}

        def edges(owner):
            for name in self.roles[owner].get("hosts", []):
                ancestors = providers[name]
                previous = len(ancestors) - 1
                if previous >= 0 and ancestors[previous] == owner:
                    yield name, owner
                    previous -= 1
                # One short witness per closing slot avoids enumerating all
                # combinations when many resources share the same name.
                if previous >= 0:
                    yield name, ancestors[previous]
                # A nested host of this name continues the same iterator.
                # It can reach every provider the outer host has yet to visit.
                for target in pending[name]:
                    if target not in visited:
                        yield name, target

        active = {}
        stack = []

        def enter(owner, step):
            visited.add(owner)
            active[owner] = len(stack)
            for name in self.roles[owner].get("provides", []):
                providers[name].append(owner)
            stack.append((owner, step, edges(owner)))

        for start in self.roles:
            if start in visited:
                continue
            enter(start, "")
            while stack:
                owner, _, outgoing = stack[-1]
                edge = next(outgoing, None)
                if edge is None:
                    for name in self.roles[owner].get("provides", []):
                        providers[name].pop()
                    del active[owner]
                    stack.pop()
                    continue
                name, target = edge
                step = f" -[{name!r}]-> {target}"
                if target in active:
                    path = "".join(part for _, part, _ in stack[active[target] + 1:])
                    yield target, target + path + step
                else:
                    enter(target, step)
