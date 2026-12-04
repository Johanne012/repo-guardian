#!/usr/bin/env python3
"""Discover Android repository evidence without inferring Google Play compliance."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OWNER = os.environ.get("GITHUB_OWNER", "Johanne012")
TOKEN = os.environ.get("GUARDIAN_PAT") or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
API = "https://api.github.com"
MOBILE_CONFIG = ("app.json", "app.config.js", "app.config.ts", "app.config.mjs")


def api_get(path: str) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "repo-guardian-android-discovery/1.1",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(API + path, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def list_repositories() -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    page = 1
    endpoint = "/user/repos" if TOKEN else f"/users/{urllib.parse.quote(OWNER, safe='')}/repos"
    while True:
        batch = api_get(f"{endpoint}?per_page=100&page={page}&sort=updated")
        if not batch:
            break
        repos.extend(
            repo for repo in batch
            if repo.get("owner", {}).get("login", "").lower() == OWNER.lower()
        )
        if len(batch) < 100:
            break
        page += 1
    return repos


def classify_paths(paths: list[str]) -> dict[str, Any]:
    lowered = {path.lower().lstrip("./") for path in paths}
    manifest_paths = sorted(p for p in lowered if p.endswith("androidmanifest.xml"))
    android_gradle_paths = sorted(
        p for p in lowered
        if p.startswith("android/") and p.endswith(("/build.gradle", "/build.gradle.kts"))
    )
    android_directory = any(p.startswith("android/") for p in lowered)
    flutter = "pubspec.yaml" in lowered
    capacitor = any(p.endswith(("capacitor.config.ts", "capacitor.config.js")) for p in lowered)
    expo_configs = sorted(p for p in MOBILE_CONFIG if p in lowered)

    signals: list[str] = []
    if manifest_paths:
        signals.append("android_manifest")
    if android_gradle_paths:
        signals.append("android_gradle_build")
    if flutter:
        signals.append("flutter_pubspec")
    if capacitor:
        signals.append("capacitor_config")
    if expo_configs:
        signals.append("expo_or_mobile_config")

    # A framework marker alone is not proof that Android is a target.
    confirmed = bool(manifest_paths or android_gradle_paths)
    framework_candidate = bool((flutter or capacitor or expo_configs) and not confirmed)
    evidence_paths = sorted(
        set(manifest_paths + android_gradle_paths
            + [p for p in lowered if p == "pubspec.yaml"
               or p.endswith(("capacitor.config.ts", "capacitor.config.js"))
               or p in MOBILE_CONFIG])
    )
    return {
        "android_candidate": confirmed or (framework_candidate and android_directory),
        "detection_level": "ANDROID_BUILD_EVIDENCE" if confirmed else (
            "FRAMEWORK_CANDIDATE_UNCONFIRMED" if framework_candidate else "NO_ANDROID_EVIDENCE"
        ),
        "signals": signals,
        "evidence_paths": evidence_paths,
        "requires_manual_confirmation": framework_candidate and not confirmed,
    }


def inspect_repo(repo: dict[str, Any]) -> dict[str, Any]:
    name = repo["name"]
    branch = repo.get("default_branch") or "main"
    try:
        encoded_branch = urllib.parse.quote(branch, safe="")
        tree = api_get(
            f"/repos/{urllib.parse.quote(OWNER, safe='')}/{urllib.parse.quote(name, safe='')}"
            f"/git/trees/{encoded_branch}?recursive=1"
        )
        paths = [item.get("path", "") for item in tree.get("tree", []) if item.get("type") == "blob"]
        result = classify_paths(paths)
        result.update({
            "repository": f"{OWNER}/{name}",
            "default_branch": branch,
            "tree_truncated": bool(tree.get("truncated")),
            "scan_status": "PARTIAL" if tree.get("truncated") else "SCANNED",
            "visibility": "private" if repo.get("private") else "public",
        })
        if tree.get("truncated"):
            result["limitations"] = ["Git tree response was truncated; absence of signals is not conclusive"]
        return result
    except Exception as exc:
        return {
            "repository": f"{OWNER}/{name}",
            "default_branch": branch,
            "android_candidate": None,
            "detection_level": "UNVERIFIED_SCAN_ERROR",
            "signals": [],
            "evidence_paths": [],
            "scan_status": "ERROR",
            "error": f"{type(exc).__name__}: {exc}",
        }


def run() -> dict[str, Any]:
    repos = list_repositories()
    results = [inspect_repo(repo) for repo in repos if not repo.get("archived")]
    candidates = [item for item in results if item.get("android_candidate") is True]
    unknown = [item for item in results if item.get("scan_status") != "SCANNED"]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "owner": OWNER,
        "authenticated": bool(TOKEN),
        "scope": "non-archived repositories visible to the configured GitHub credential and owned by configured owner",
        "coverage_note": (
            "GUARDIAN_PAT configured; coverage depends on its repository access"
            if os.environ.get("GUARDIAN_PAT") else
            "GITHUB_TOKEN configured; visibility depends on token permissions"
            if os.environ.get("GITHUB_TOKEN") else
            "Unauthenticated public-repository listing only"
        ),
        "total_repositories": len(results),
        "android_candidates": len(candidates),
        "scan_errors_or_partial": len(unknown),
        "policy_compliance_assessed": False,
        "release_readiness_assessed": False,
        "results": results,
        "interpretation": "Structure discovery only. Android build evidence is not a Google Play compliance verdict.",
    }


def main() -> None:
    report = run()
    output = Path(os.environ.get("ANDROID_REPORT_PATH", "android-readiness-discovery.json"))
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Android discovery: {report['android_candidates']} candidates / "
          f"{report['total_repositories']} repositories; "
          f"{report['scan_errors_or_partial']} partial/errors")
    for item in report["results"]:
        if item.get("android_candidate") or item.get("scan_status") != "SCANNED":
            print(f"- {item['repository']}: {item.get('scan_status')} "
                  f"level={item.get('detection_level')} signals={','.join(item.get('signals', []))}")


if __name__ == "__main__":
    main()
