import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("workflow", Path(__file__).resolve().parents[2] / "scripts/check_workflow.py")
workflow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(workflow)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.record = {"ticket": "AI-010", "kind": "implementation", "owner": "Codex", "phase": 1,
                       "dependencies": [], "allowed_paths": ["src/aiad/hardware/"],
                       "validation_commands": ["unit tests"], "reviewer": "Claude",
                       "review_status": "pending", "skills": [], "notes": ""}
        self.gates = {"architecture": {"status": "approved", "evidence": "verified review"}}

    def check(self, paths=None, branch="codex/task"):
        return workflow.validate(self.record, self.gates, paths or ["src/aiad/hardware/detector.py"], branch)

    def test_valid_scoped_change(self):
        self.assertEqual(self.check(), [])

    def test_pending_gate_blocks(self):
        self.gates["architecture"]["status"] = "pending_verification"
        self.assertTrue(self.check())

    def test_outside_scope(self):
        self.assertTrue(self.check(["src/aiad/security/keys.py"]))

    def test_protected_branch(self):
        self.assertTrue(self.check(branch="develop"))

    def test_docs_cannot_hide_product(self):
        self.record["kind"] = "documentation"
        self.assertTrue(self.check())

    def test_governance_cannot_hide_product(self):
        self.record["kind"] = "governance"
        self.assertTrue(self.check())

    def test_instruction_change_requires_governance(self):
        self.record["allowed_paths"] = ["AGENTS.md"]
        self.assertTrue(self.check(["AGENTS.md"]))

    def test_whole_repository_scope_rejected(self):
        for scope in ["./", "../", "*", "C:/", ""]:
            self.record["allowed_paths"] = [scope]
            self.assertTrue(self.check())

    def test_phase_two_needs_onboarding(self):
        self.record["phase"] = 2
        self.assertTrue(self.check())

    def test_unfinished_dependency(self):
        self.record["dependencies"] = [{"status": "READY", "evidence": "ticket"}]
        self.assertTrue(self.check())

    def test_self_review(self):
        self.record.update(review_status="approved", reviewer="Codex")
        self.assertTrue(self.check())

    def test_change_record_updatable_by_scoped_implementation(self):
        self.record["allowed_paths"] = ["src/aiad/hardware/", workflow.RECORD_FILE]
        self.assertEqual(self.check([workflow.RECORD_FILE, "src/aiad/hardware/detector.py"]), [])

    def test_change_record_still_needs_scope(self):
        self.assertTrue(self.check([workflow.RECORD_FILE]))

    def test_other_governance_files_still_blocked_for_implementation(self):
        self.record["allowed_paths"] = ["docs/governance/"]
        self.assertTrue(self.check(["docs/governance/GATES.json"]))

    def test_sensitive_files(self):
        self.record["allowed_paths"] = ["src/aiad/hardware/"]
        self.assertTrue(self.check(["src/aiad/hardware/.env"]))


if __name__ == "__main__":
    unittest.main()
