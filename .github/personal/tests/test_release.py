import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock
from types import SimpleNamespace

PERSONAL = Path(__file__).resolve().parents[1]
TEST_TEMP = PERSONAL.parents[1] / "work/personal-tests"
TEST_TEMP.mkdir(parents=True, exist_ok=True)
spec = importlib.util.spec_from_file_location("personal_release", PERSONAL / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
SIGNATURE = bytes.fromhex("8b1202b96a612038727b930214d7a03213f5b9e6efae3318ee3b2dce24b36aae")


def string(value):
    data = value.encode()
    length = len(data)
    prefix = bytearray()
    while length >= 128:
        prefix.append((length & 127) | 128)
        length >>= 7
    prefix.append(length)
    return prefix + data


def bundle(assembly, compressed=0):
    offset = 256
    header = offset + len(assembly)
    result = bytearray(offset)
    struct.pack_into("<q", result, 8, header)
    result[16:48] = SIGNATURE
    result.extend(assembly)
    result.extend(struct.pack("<IIi", 6, 0, 1) + string("fixture") + bytes(40))
    result.extend(struct.pack("<qqqB", offset, len(assembly), compressed, 1) + string("Plain Craft Launcher 2.dll"))
    return result


class DiscoveryTests(unittest.TestCase):
    def item(self, tag, date="2026-10-21T00:00:00Z", draft=False, prerelease=False):
        return dict(tag_name=tag, published_at=date, draft=draft, prerelease=prerelease)

    def test_only_unpublished_stable_releases_are_selected_in_order(self):
        upstream = [self.item("v2.17.0"), self.item("v2.16.0", "2026-10-20T23:00:00Z"),
                    self.item("v2.18.0-beta.1", prerelease=True), self.item("v2.18.0", draft=True),
                    self.item("v2.14.0", "2026-09-01T00:00:00Z")]
        self.assertEqual(release.candidates(upstream, []), ["v2.16.0", "v2.17.0"])

    def test_draft_retries_and_published_releases_are_idempotent(self):
        upstream = [self.item("v2.15.1"), self.item("v2.16.0")]
        existing = [self.item("v2.15.1-regionfree.1"), self.item("v2.16.0-regionfree.1", draft=True)]
        self.assertEqual(release.candidates(upstream, existing), ["v2.16.0"])

    def test_untrusted_tags_are_rejected(self):
        for tag in ("../dev", "v1;echo bad", "-v1", "v1\nmalicious", "v1/other"):
            with self.assertRaises(ValueError):
                release.valid_tag(tag)


class SourcePatchTests(unittest.TestCase):
    def source(self):
        return (PERSONAL / "tests/fixtures/current-policy.cs.txt").read_text(encoding="utf-8")

    def test_refactored_policy_preserves_everything_except_two_members(self):
        original = self.source()
        patched = release.patch_policy(original)
        self.assertIn("internal static bool IsRestricted => false;", patched)
        self.assertIn("Check(string feature, bool showHint = true) => true;", patched)
        self.assertEqual(original.split("    internal static void ThrowIfRestricted")[1],
                         patched.split("    internal static void ThrowIfRestricted")[1])
        self.assertEqual(original.split("    internal static bool IsRestricted")[0],
                         patched.split("    internal static bool IsRestricted")[0])

    def test_original_release_and_crlf_are_supported(self):
        original = self.source().replace("Common.", "ModBase.")
        original = original.replace("using PCL.Core.App.Localization;\nusing PCL.Core.App.Region;",
                                    "using PCL.Core.App.Region;\nusing PCL.Core.App.Localization;\nusing PCL.Core.UI;")
        patched = release.patch_policy(original.replace("\n", "\r\n"))
        self.assertIn("IsRestricted => false;", patched)
        self.assertNotIn("\n", patched.replace("\r\n", ""))
        self.assertIn("throw new ModBase.CancelledException();", patched)

    def test_unknown_logic_and_changed_signature_are_rejected(self):
        for text in (self.source().replace("return false;", "Audit(); return false;"),
                     self.source().replace("bool showHint = true", "bool showHint = false")):
            with self.assertRaises(RuntimeError):
                release.patch_policy(text)

    def test_launchercommon_and_new_hint_api_preserve_other_members(self):
        original = (PERSONAL / "tests/fixtures/2026-11-01-policy.cs.txt").read_text(encoding="utf-8")
        for source in (original, original.replace("\n", "\r\n")):
            patched = release.patch_policy(source)
            self.assertIn("IsRestricted => false;", patched)
            self.assertIn("Check(string feature, bool showHint = true) => true;", patched)
            prefix, _, suffix = source.partition("    internal static bool IsRestricted")
            self.assertTrue(patched.startswith(prefix))
            tail = source[source.index("    internal static void ThrowIfRestricted"):]
            self.assertTrue(patched.endswith(tail))
            self.assertIn("throw new CancelledException();", patched)

    def test_modern_policy_unknown_logic_is_rejected(self):
        original = (PERSONAL / "tests/fixtures/2026-11-01-policy.cs.txt").read_text(encoding="utf-8")
        for source in (original.replace("Hints.Error", "Hints.Warning"),
                       original.replace("return false;", "Audit(); return false;")):
            with self.assertRaisesRegex(RuntimeError, "logic changed"):
                release.patch_policy(source)


    def test_unified_region_hint_preserves_non_target_members(self):
        original = (PERSONAL / "tests/fixtures/2026-11-04-policy.cs.txt").read_text(encoding="utf-8")
        for source in (original, original.replace("\n", "\r\n")):
            patched = release.patch_policy(source)
            self.assertIn("IsRestricted => false;", patched)
            self.assertIn("Check(string feature, bool showHint = true) => true;", patched)
            self.assertEqual(source.split("    internal static bool IsRestricted")[0],
                             patched.split("    internal static bool IsRestricted")[0])
            self.assertEqual(source.split("    internal static void ThrowIfRestricted")[1],
                             patched.split("    internal static void ThrowIfRestricted")[1])

    def test_unified_hint_unknown_control_flow_is_rejected(self):
        original = (PERSONAL / "tests/fixtures/2026-11-04-policy.cs.txt").read_text(encoding="utf-8")
        for source in (original.replace("if (!assessment.IsRestricted)", "if (assessment.IsRestricted)"),
                       original.replace("return false;", "Audit(); return false;")):
            with self.assertRaisesRegex(RuntimeError, "logic changed"):
                release.patch_policy(source)


    def test_avalonia_bridge_preserves_other_members_and_line_endings(self):
        original = (PERSONAL / "tests/fixtures/2026-11-20-bridge.cs.txt").read_text(encoding="utf-8")
        for source in (original, original.replace("\n", "\r\n")):
            patched = release.patch_bridge(source)
            self.assertIn("public bool IsRestricted => false;", patched)
            self.assertIn("public bool Check(string feature) => true;", patched)
            self.assertEqual(source.split("    public bool IsRestricted")[0],
                             patched.split("    public bool IsRestricted")[0])
            self.assertEqual(source.split("    public void ThrowIfRestricted")[1],
                             patched.split("    public void ThrowIfRestricted")[1])
            self.assertEqual(source.count("\r\n") > 0, patched.count("\r\n") > 0)

    def test_avalonia_bridge_unknown_logic_is_rejected(self):
        original = (PERSONAL / "tests/fixtures/2026-11-20-bridge.cs.txt").read_text(encoding="utf-8")
        for source in (original.replace("return false;", "Audit(); return false;"),
                       original.replace("if (!assessment.IsRestricted)", "if (assessment.IsRestricted)"),
                       original.replace("_Assess().IsRestricted", "OtherPolicy.IsRestricted")):
            with self.assertRaisesRegex(RuntimeError, "bridge changed"):
                release.patch_bridge(source)

    def test_policy_path_requires_exactly_one_known_layout(self):
        for path in (release.POLICY, release.BRIDGE):
            with mock.patch.object(release, "git", return_value=path):
                self.assertEqual(release.policy_path("dev"), path)
        for paths in (release.CORE_REGION, release.POLICY + "\n" + release.BRIDGE):
            with mock.patch.object(release, "git", return_value=paths):
                with self.assertRaisesRegex(RuntimeError, "layout"):
                    release.policy_path("dev")

    def test_missing_policy_is_allowed_only_after_audited_removal(self):
        for ancestor in ("different-commit", release.REGION_REMOVAL):
            with mock.patch.object(release, "git", side_effect=["", ancestor]):
                if ancestor == release.REGION_REMOVAL:
                    self.assertIsNone(release.policy_path("dev"))
                else:
                    with self.assertRaisesRegex(RuntimeError, "layout"):
                        release.policy_path("dev")

    def test_unmodified_release_requires_both_audited_region_files(self):
        entries = "\n".join(f"100644 blob {sha}\t{name}" for name, sha in release.OPEN_REGION_BLOBS.items())
        with mock.patch.object(release, "git", return_value=entries):
            self.assertTrue(release.upstream_already_allows_downloads("dev", release.BRIDGE))
            self.assertFalse(release.upstream_already_allows_downloads("dev", release.POLICY))
        for changed in (entries.splitlines()[0], entries.replace("100644", "100755", 1)):
            with mock.patch.object(release, "git", return_value=changed):
                self.assertFalse(release.upstream_already_allows_downloads("dev", release.BRIDGE))


class SyncPermissionTests(unittest.TestCase):
    def test_workflow_permission_failure_has_actionable_message(self):
        failure = SimpleNamespace(returncode=1, stdout=b"", stderr=(
            b"refusing to allow a GitHub App to update workflow without `workflows` permission"))
        with mock.patch.object(release.subprocess, "run", return_value=failure):
            with self.assertRaisesRegex(RuntimeError, "Configure repository secret SYNC_TOKEN"):
                release.git("push", "origin", "test")

    def test_other_git_failures_do_not_claim_permission_problem(self):
        failure = SimpleNamespace(returncode=1, stdout=b"", stderr=b"non-fast-forward")
        with mock.patch.object(release.subprocess, "run", return_value=failure):
            with self.assertRaises(RuntimeError) as caught:
                release.git("push", "origin", "test")
        self.assertIn("non-fast-forward", str(caught.exception))
        self.assertNotIn("SYNC_TOKEN", str(caught.exception))


class BinaryPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        process = subprocess.run(["dotnet", "build", str(PERSONAL / "tests/Fixture"), "-c", "Release"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if process.returncode:
            raise RuntimeError(process.stdout + process.stderr)
        cls.fixture = PERSONAL / "tests/Fixture/bin/Release/net8.0"
        cls.assembly = (cls.fixture / "Plain Craft Launcher 2.dll").read_bytes()
        cls.tool = PERSONAL / "RegionPatch/bin/Release/net8.0/RegionPatch.dll"

    def run_patcher(self, source, output, report):
        return subprocess.run(["dotnet", str(self.tool), str(source), str(output), str(report)], capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_return_values_and_throw_wrapper_execute_correctly(self):
        with tempfile.TemporaryDirectory(prefix="pcl-test-", dir=TEST_TEMP) as temporary:
            directory = Path(temporary)
            source, output, report = [directory / n for n in ("original.exe", "patched.exe", "report.json")]
            source.write_bytes(bundle(self.assembly))
            result = self.run_patcher(source, output, report)
            self.assertEqual(result.returncode, 0, result.stderr)
            metadata = json.loads(report.read_text())
            self.assertTrue(metadata["outsideApprovedIlIdentical"])
            self.assertEqual(len(metadata["methods"]), 2)
            modified = output.read_bytes()
            for index, (old, new) in enumerate(zip(source.read_bytes(), modified)):
                if old != new:
                    self.assertTrue(any(r["Offset"] <= index < r["Offset"] + r["Length"] for r in metadata["methods"]))
            dll = directory / "Plain Craft Launcher 2.dll"
            dll.write_bytes(modified[256:256 + len(self.assembly)])
            shutil.copyfile(self.fixture / "Plain Craft Launcher 2.runtimeconfig.json", directory / "Plain Craft Launcher 2.runtimeconfig.json")
            behavior = subprocess.run(["dotnet", str(dll)], capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(behavior.returncode, 0, behavior.stderr)
            self.assertEqual(json.loads(behavior.stdout), dict(restricted=False, allowed=True, threw=False))
            # Already-patched inputs must not be silently accepted as new official inputs.
            self.assertNotEqual(self.run_patcher(output, directory / "again.exe", directory / "again.json").returncode, 0)

    def test_malformed_and_compressed_inputs_never_create_output(self):
        with tempfile.TemporaryDirectory(prefix="pcl-test-", dir=TEST_TEMP) as temporary:
            directory = Path(temporary)
            for data in (b"not a bundle", bundle(self.assembly, compressed=1)):
                source = directory / "input.exe"
                source.write_bytes(data)
                output = directory / "output.exe"
                result = self.run_patcher(source, output, directory / "report.json")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(output.exists())


class BridgeBinaryPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        process = subprocess.run(["dotnet", "build", str(PERSONAL / "tests/BridgeFixture"), "-c", "Release"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace")
        if process.returncode:
            raise RuntimeError(process.stdout + process.stderr)
        cls.fixture = PERSONAL / "tests/BridgeFixture/bin/Release/net8.0"
        cls.tool = PERSONAL / "RegionPatch/bin/Release/net8.0/RegionPatch.dll"

    def assert_behavior(self, directory):
        shutil.copyfile(self.fixture / "PCL.Launcher.runtimeconfig.json", directory / "PCL.Launcher.runtimeconfig.json")
        result = subprocess.run(["dotnet", str(directory / "PCL.Launcher.dll")],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), dict(restricted=False, allowed=True, threw=False))

    def test_standalone_instance_methods_execute_and_only_il_changes(self):
        with tempfile.TemporaryDirectory(dir=TEST_TEMP) as temporary:
            directory = Path(temporary)
            output, report = directory / "PCL.Launcher.dll", directory / "report.json"
            original = self.fixture / "PCL.Launcher.dll"
            subprocess.run(["dotnet", str(self.tool), str(original), str(output), str(report)], check=True)
            detail = json.loads(report.read_text())
            self.assertTrue(detail["outsideApprovedIlIdentical"])
            self.assertEqual(len(detail["methods"]), 2)
            self.assertEqual(len(original.read_bytes()), len(output.read_bytes()))
            for offset, (before, after) in enumerate(zip(original.read_bytes(), output.read_bytes())):
                if before != after:
                    self.assertTrue(any(r["Offset"] <= offset < r["Offset"] + r["Length"] for r in detail["methods"]))
            self.assert_behavior(directory)

    def test_zip_preserves_other_payloads_and_patched_dll_executes(self):
        with tempfile.TemporaryDirectory(dir=TEST_TEMP) as temporary:
            directory = Path(temporary)
            source, output, report = [directory / n for n in ("original.zip", "patched.zip", "report.json")]
            payloads = {"PCL.Launcher.dll": (self.fixture / "PCL.Launcher.dll").read_bytes(),
                        "nested/config.json": b'{"preserve":true}', "PCL.Launcher.exe": bytes(range(256))}
            with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.comment = b"upstream-comment"
                for name, content in payloads.items():
                    archive.writestr(name, content)
            release.TEMP_ROOT.mkdir(parents=True, exist_ok=True)
            release.patch_archive(source, output, report, self.tool)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist(), list(payloads))
                self.assertEqual(archive.comment, b"upstream-comment")
                for name, content in payloads.items():
                    if name != "PCL.Launcher.dll":
                        self.assertEqual(archive.read(name), content)
                (directory / "PCL.Launcher.dll").write_bytes(archive.read("PCL.Launcher.dll"))
            detail = json.loads(report.read_text())
            self.assertTrue(detail["assemblyVerification"]["outsideApprovedIlIdentical"])
            self.assertEqual(len(detail["unchangedPackageFiles"]), 2)
            self.assert_behavior(directory)

    def test_zip_missing_or_duplicate_main_assembly_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=TEST_TEMP) as temporary:
            directory = Path(temporary)
            for entries in (("nested/PCL.Launcher.dll",), ("PCL.Launcher.dll", "PCL.Launcher.dll")):
                source = directory / "input.zip"
                with zipfile.ZipFile(source, "w") as archive:
                    for entry in entries:
                        archive.writestr(entry, b"placeholder")
                output = directory / "output.zip"
                with self.assertRaises(RuntimeError):
                    release.patch_archive(source, output, directory / "report.json", self.tool)
                self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
