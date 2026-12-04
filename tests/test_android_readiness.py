import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "agent" / "android_readiness.py"
SPEC = importlib.util.spec_from_file_location("android_readiness", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class AndroidDiscoveryTests(unittest.TestCase):
    def test_manifest_is_android_build_evidence(self):
        result = MODULE.classify_paths(["app/src/main/AndroidManifest.xml"])
        self.assertTrue(result["android_candidate"])
        self.assertEqual("ANDROID_BUILD_EVIDENCE", result["detection_level"])

    def test_android_gradle_build_is_evidence(self):
        result = MODULE.classify_paths(["android/app/build.gradle.kts"])
        self.assertTrue(result["android_candidate"])
        self.assertIn("android_gradle_build", result["signals"])

    def test_flutter_pubspec_alone_is_unconfirmed(self):
        result = MODULE.classify_paths(["pubspec.yaml", "lib/main.dart"])
        self.assertFalse(result["android_candidate"])
        self.assertEqual("FRAMEWORK_CANDIDATE_UNCONFIRMED", result["detection_level"])
        self.assertTrue(result["requires_manual_confirmation"])

    def test_flutter_with_android_directory_is_candidate(self):
        result = MODULE.classify_paths(["pubspec.yaml", "android/settings.gradle"])
        self.assertTrue(result["android_candidate"])

    def test_web_only_project_is_not_candidate(self):
        result = MODULE.classify_paths(["package.json", "src/main.ts", "index.html"])
        self.assertFalse(result["android_candidate"])
        self.assertEqual("NO_ANDROID_EVIDENCE", result["detection_level"])

    def test_root_gradle_alone_is_not_android_evidence(self):
        result = MODULE.classify_paths(["build.gradle", "src/main/java/App.java"])
        self.assertFalse(result["android_candidate"])

    def test_detection_is_not_a_compliance_verdict(self):
        result = MODULE.classify_paths(["app/src/main/AndroidManifest.xml"])
        self.assertNotIn("policy_compliant", result)
        self.assertNotIn("release_ready", result)


if __name__ == "__main__":
    unittest.main()
