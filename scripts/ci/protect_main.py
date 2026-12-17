"""Install the reviewed, additive GitHub ruleset from a trusted main checkout."""

import argparse
import json
from pathlib import Path
import subprocess

REPO = "Sarfia-786/rj-deeptutor"
RULESET = Path(__file__).with_name("main-ruleset.json")


def api(path, data=None):
    command = ["gh", "api", f"repos/{REPO}/{path}"]
    if data is not None:
        command += ["--method", "POST", "--input", "-"]
    return json.loads(subprocess.check_output(command, input=data))


def check_contexts(spec, checks):
    required = next(rule for rule in spec["rules"] if rule["type"] == "required_status_checks")
    contexts = {
        (row["context"], row["integration_id"])
        for row in required["parameters"]["required_status_checks"]
    }
    passed = {
        (row["name"], row["app"]["id"])
        for row in checks
        if row["status"] == "completed" and row["conclusion"] == "success"
    }
    missing = contexts - passed
    if missing:
        raise SystemExit(f"Missing successful GitHub Actions checks: {sorted(missing)}")
    print(f"Verified {len(contexts)} successful check names and app IDs.")


def verify_active(spec, live):
    for key in ("name", "target", "conditions", "enforcement", "bypass_actors"):
        if live.get(key) != spec[key]:
            raise SystemExit(f"Ruleset mismatch in {key}. Review the existing rules in GitHub.")
    for rule in spec["rules"]:
        actual = next((r for r in live["rules"] if r["type"] == rule["type"]), None)
        if actual is None:
            raise SystemExit(f"Missing {rule['type']} rule")
        for key, value in rule.get("parameters", {}).items():
            current = actual["parameters"].get(key)
            if key == "required_status_checks":
                if current and all(item in current for item in value):
                    continue
            if current != value:
                raise SystemExit(
                    f"Unexpected value for {key}. Review the existing rules in GitHub."
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Create the ruleset when absent")
    args = parser.parse_args()
    data = RULESET.read_bytes()
    spec = json.loads(data)
    branch = api("branches/main")
    sha = branch["commit"]["sha"]
    print(f"Checking {REPO} at {sha}")
    check_contexts(spec, api(f"commits/{sha}/check-runs?per_page=100")["check_runs"])
    matching = [rule for rule in api("rulesets?per_page=100") if rule["name"] == spec["name"]]
    if len(matching) > 1:
        raise SystemExit("Duplicate rulesets. Reconcile them in GitHub first.")
    if matching:
        identifier = matching[0]["id"]
    elif not args.apply:
        print("Dry run. The named ruleset is absent. Use --apply for installation.")
        return
    else:
        if subprocess.check_output(["git", "show", f"{sha}:scripts/ci/main-ruleset.json"]) != data:
            raise SystemExit("Use the reviewed ruleset from current main")
        identifier = api("rulesets", data)["id"]
    verify_active(spec, api(f"rulesets/{identifier}"))
    print(f"Verified https://github.com/{REPO}/rules/{identifier}")


if __name__ == "__main__":
    main()
