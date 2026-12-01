"""Check resource settings from rendered Compose JSON on stdin."""
import json
import math
import re
import sys


def main():
    try:
        services = json.load(sys.stdin)["services"]
        errors = []
        for service, prefix in (("llm", "LLM"), ("watcher", "WATCHER")):
            values = services[service]
            for key, suffix in (("cpus", "CPUS"), ("mem_limit", "MEM")):
                number = float(values.get(key, 0))
                if not math.isfinite(number) or number <= 0:
                    errors.append(f"{prefix}_{suffix} must specify a positive limit (zero is unlimited)")
        command = services["llm"]["command"]
        for flag, name in (("-t", "LLM_THREADS"), ("-c", "LLM_CTX")):
            value = command[command.index(flag) + 1]
            if not re.fullmatch(r"[1-9][0-9]{0,9}", value) or int(value) > 2_147_483_647:
                errors.append(f"{name} must be a positive 32-bit integer")
    except (ValueError, KeyError, TypeError, IndexError):
        sys.exit("Could not check the rendered watcher and llm resource configuration")
    if errors:
        sys.exit("\n".join(errors))


if __name__ == "__main__":
    main()
