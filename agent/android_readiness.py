#!/usr/bin/env python3
"""Discover Android-capable repositories and report evidence without claiming policy compliance.

This is a repository-structure inventory only. It deliberately does not infer
Google Play approval, policy compliance, or release readiness from filenames.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OWNER = os.environ.get("GITHUB_OWNER", "Johanne012")
TOKEN = os.environ.get("GUARDIAN_PAT") or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
API = "https://api.github.com"

ANDROID_EXACT = (
    "androidmanifest.xml",
    "android/build.gradle",
    "android/build.gradle.kts",
    "android/app/build.gradle",
    "android/app/build.gradle.kts",
    "pubspec.yaml",
    "capacitor.config.ts",
    "capacitor.config.js",
)
MOBILE_CONFIG = ("app.json", "app.config.js", "app.config.ts", "app.config.mjs")


def api_get(path: str) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "repo-guardian-android-discovery/1.0",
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
    endpoint = "/user/repos" if TOKEN else f"/users/{OWNER}/repos"
    while True:
        try:
            batch = api_get(f"{endpoint}?per_page=100&page={page}&sort=updated")
        except urllib.error.HTTPError as exc:
            if TOKEN and exc.code in (401, 403):
                raise RuntimeError(f"Authenticated repository listing failed: HTTP {exc.code}") from exc
            raise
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
    lowered = {path.lower() for path in paths}
    manifest = any(path.endswith("androidmanifest.xml") for path in lowered)
    gradle = any(path.endswith(("/build.gradle", "/build.gradle.kts")) for path in lowered)
    flutter = "pubspec.yaml" in lowered
    capacitor = any(path.endswith(("capacitor.config.ts", "capacitor.config.js")) for path in lowered)
    expo_candidates = [p for p in MOBILE_CONFIG if p in lowered]
    signals = []
    if manifest:
        signals.append("android_manifest")
    if gradle:
        signals.append("gradle_build_file")
    if flutter:
        signals.append("pubspec_yaml")
    if capacitor:
        signals.append("capacitor_config")
    if expo_candidates:
        signals.append("mobile_app_config_candidate")
    detected = manifest or (gradle and (flutter or capacitor or bool(expo_candidates))) or flutter or capacitor
    return {
        "android_candidate": detected,
        "signals": signals,
        "evidence_paths": sorted(
            path for path in paths
            if path.lower().endswith(("androidmanifest.xml", "build.gradle", "build.gradle.kts",
                                      "pubspec.yaml", "capacitor.config.ts", "capacitor.config.js"))
            or path.lower() in MOBILE_CONFIG
        ),
    }


def inspect_repo(repo: dict[str, Any]) -> dict[str, Any]:
    name = repo["name"]
    branch = repo.get("default_branch") or "main"
    try:
        tree = api_get(f"/repos/{OWNER}/{name}/git/trees/{branch}?recursive=1")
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
        "coverage_note": ("GUARDIAN_PAT configured; coverage depends on its repository access" if os.environ.get("GUARDIAN_PAT") else ("GITHUB_TOKEN configured; GitHub Actions token is usually limited to this repository" if os.environ.get("GITHUB_TOKEN") else "Unauthenticated public-repository listing only")),
        "total_repositories": len(results),
        "android_candidates": len(candidates),
        "scan_errors_or_partial": len(unknown),
        "policy_compliance_assessed": False,
        "release_readiness_assessed": False,
        "results": results,
        "interpretation": "Structure discovery only. Candidate detection is not a Google Play compliance verdict.",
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
                  f"candidate={item.get('android_candidate')} signals={','.join(item.get('signals', []))}")


if __name__ == "__main__":
    main()
