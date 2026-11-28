"""Reference and query inventory from source versions and calendar identities."""
import re


def calendar(sources):
    groups = {}
    for key in sources.qkeys:
        match = re.fullmatch(r"(.*\d{4})-Q([1-4])", key)
        if match is None:
            raise ValueError(f"Unrecognized period {key}")
        groups.setdefault(match[1] + "-annual", {})[int(match[2])] = key
    return {key: [quarters[n] for n in (1, 2, 3, 4)] for key, quarters in groups.items()
            if set(quarters) == {1, 2, 3, 4}}


def inventory(sources):
    annuals = sorted(calendar(sources))
    edits = list(sources.edited)
    stable = sorted(set(sources.qkeys) - set(edits))
    return ([["current", key] for key in [*edits, *annuals, *stable]]
            + [["original", key] for key in sorted([*sources.qkeys, *annuals])])


class IndependentCalculation:
    def __init__(self, sources):
        self.sources = sources
        self.years = calendar(sources)
        self.cache = {}

    def expected(self, role, key, work):
        identity = role, key
        if identity not in self.cache:
            if key in self.years:
                value = sum(self.expected(role, quarter, work) for quarter in self.years[key])
            else:
                operands = self.sources.pair("old" if role == "original" else "new", key, work)
                value = operands[0] - operands[1]
            self.cache[identity] = value
        return self.cache[identity]
