#!/usr/bin/env python3
"""Read-only LeapSkill package check; stdout is exactly one JSON object."""

import json
import re
import sys
from pathlib import Path


REQUIRED = (
    "SKILL.md", "MANIFEST.json", "scripts/selfcheck.py", "scripts/collage.py",
    "scripts/package_skill.py", "scripts/handcraft.py", "scripts/plog.py",
    "README.md", "references/decisions.md",
    "references/visual-rules.md", "references/execution.md", "eval/test_collage.py",
    "eval/test_plog.py",
)
FORBIDDEN = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".env", ".DS_Store", "Thumbs.db", "id_rsa", "id_ed25519",
}


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON field: " + key)
            result[key] = value
        return result
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def check(root):
    errors, warnings, checked = [], [], []

    def require(condition, message):
        if not condition:
            errors.append(message)

    for name in REQUIRED:
        item = root / name
        require(item.is_file() and item.stat().st_size > 0, "missing/empty: " + name)
        checked.append(name)
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "checked": checked}
    for item in root.rglob("*"):
        relative = item.relative_to(root)
        require(not item.is_symlink(), "symlink forbidden: " + relative.as_posix())
        require(not any(p in FORBIDDEN or p.startswith(".") or ".." in p
                        for p in relative.parts),
                "unsafe/cache/hidden path: " + relative.as_posix())
        require(item.suffix.lower() not in {".pem", ".key", ".pyc", ".p12"},
                "credential/cache filename: " + relative.as_posix())
    try:
        manifest = read_json(root / "MANIFEST.json")
        require(isinstance(manifest, dict), "manifest must be an object")
        if not isinstance(manifest, dict):
            raise ValueError("manifest object required")
        required = {
            "schema_version": str, "type": str, "slug": str, "name": str,
            "display_name": str, "version": str, "version_tag": str,
            "description": str, "publisher": dict, "distribution": dict,
            "install_policy": dict, "capabilities": dict, "requires": dict,
            "selfcheck": str, "tested_with": dict,
        }
        for field, kind in required.items():
            value = manifest.get(field)
            require(isinstance(value, kind) and (kind is dict or bool(value.strip())),
                    "missing/invalid field: " + field)
        if errors:
            raise ValueError("manifest field types failed")
        slug = manifest["slug"]
        require(bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", slug)),
                "invalid slug")
        require(root.name == slug == manifest["name"], "directory/slug/name mismatch")
        require(manifest["schema_version"] == "1.0.0", "schema_version must be 1.0.0")
        require(manifest["type"] == "skill", "type must be skill")
        require(bool(re.fullmatch(
            r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
            r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
            r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", manifest["version"])),
            "invalid semantic version")
        require(manifest["version_tag"] == "v" + manifest["version"],
                "version_tag mismatch")
        require(manifest["selfcheck"] == "scripts/selfcheck.py", "selfcheck path mismatch")
        # JSON mappings are valid YAML 1.2: this package uses that subset so the
        # selfcheck remains independent of third-party YAML packages.
        skill = (root / "SKILL.md").read_text(encoding="utf-8")
        require(skill.startswith("---\n"), "frontmatter must start at byte zero")
        header = skill.split("---\n", 2)
        frontmatter = json.loads(header[1])
        require(frontmatter.get("name") == slug, "frontmatter name mismatch")
        description = frontmatter.get("description")
        require(isinstance(description, str) and bool(description.strip()),
                "frontmatter description empty")
        publisher = manifest["publisher"]
        require(publisher.get("type") in {"official", "fde", "enterprise"},
                "publisher.type invalid")
        require(isinstance(publisher.get("id"), str) and bool(re.fullmatch(
            r"[a-z0-9][a-z0-9-]*", publisher["id"])), "publisher.id invalid")
        require(isinstance(publisher.get("name"), str) and bool(publisher["name"].strip()),
                "publisher.name missing")
        distribution = manifest["distribution"]
        require(distribution.get("tier") == "standard", "distribution.tier invalid")
        visibility = distribution.get("visibility", {})
        require(isinstance(visibility, dict)
                and visibility.get("scope") in {"general", "pending"},
                "distribution.visibility invalid")
        require(set(distribution) <= {"tier", "visibility"}
                and set(visibility) <= {"scope"}, "target routing fields forbidden")
        require(manifest.get("submission_intent") == "general",
                "submission_intent must be general")
        require("publication_suggestion" not in manifest, "target suggestion forbidden")
        policy = manifest["install_policy"]
        require(policy.get("install") in {"default", "optional"}, "install policy invalid")
        require(policy.get("update") in {"silent", "manual"}, "update policy invalid")
        known = {"disk_read", "disk_write", "network", "destructive",
                 "browser_automation", "memory", "cron"}
        for key, value in manifest["capabilities"].items():
            require((key in known or key.startswith("x_")) and type(value) is bool,
                    "capability invalid: " + key)
        require(manifest["capabilities"].get("disk_read") is True
                and manifest["capabilities"].get("disk_write") is True
                and manifest["capabilities"].get("destructive") is True
                and manifest["capabilities"].get("network") is False,
                "capabilities must match local render and owned-file cleanup")
        for runtime, constraint in manifest["requires"].items():
            actual = manifest["tested_with"].get(runtime)
            require(isinstance(actual, str), "tested runtime missing: " + runtime)
            if not isinstance(actual, str):
                continue
            version = tuple(int(p) for p in actual.split("."))
            for term in constraint.split(","):
                match = re.fullmatch(r"(>=|<)(\d+(?:\.\d+)*)", term)
                require(match is not None, "unsupported runtime constraint: " + runtime)
                if match:
                    bound = tuple(int(p) for p in match[2].split("."))
                    width = max(len(version), len(bound))
                    left = version + (0,) * (width - len(version))
                    right = bound + (0,) * (width - len(bound))
                    require(left >= right if match[1] == ">=" else left < right,
                            "tested runtime below/outside requirement: " + runtime)
        for name in ("SKILL.md", "README.md"):
            content = (root / name).read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)]+)\)", content):
                resource = Path(target)
                require(not resource.is_absolute() and ".." not in resource.parts
                        and (root / resource).is_file(), "broken/unsafe reference: " + target)
        if publisher.get("id") == "local-draft":
            require(manifest.get("lifecycle") == "draft", "draft publisher requires draft")
            warnings.append("Local draft publisher is unverified; not submit-ready.")
        warnings.append("Real-photo acceptance, Leap runtime and official scoring need separate evidence.")
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        errors.append("invalid package metadata: " + str(exc))
    return {"ok": not errors, "errors": errors, "warnings": warnings, "checked": checked}


if __name__ == "__main__":
    try:
        report = check(Path(__file__).resolve().parents[1])
    except Exception as exc:
        report = {"ok": False, "errors": [str(exc)], "warnings": [], "checked": []}
    print(json.dumps(report, ensure_ascii=True))
    sys.exit(0 if report["ok"] else 1)
