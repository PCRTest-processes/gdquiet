"""The GitHub workflows: release order, the release list pushed to GD Quiet's helper, the pinned
Node, releasing and deploying from GitHub."""

from __future__ import annotations

import importlib
import re
import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)


ROOT = APP_DIR.parent


class WorkflowTests(unittest.TestCase):
    def test_8_both_workflows_add_the_installer_release(self) -> None:
        for name in ("cloudflare-sync.yml", "release.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn('releases/tags/installer', text, name)
            self.assertNotIn("unique_by", text, name)        # it sorted the list oldest first
            self.assertIn("index($inst.id)", text, name)


class ReleaseOrderTests(unittest.TestCase):
    def test_2_workflows_keep_the_order(self) -> None:
        for name in ("cloudflare-sync.yml", "release.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertNotIn("unique_by", text, name)
        self.assertIn("function newestFirst", (ROOT / "cloudflare" / "src" / "index.js").read_text(encoding="utf-8"))


WORKFLOWS = ROOT / ".github" / "workflows"
NODE = "24.13.0"


def jobs(text: str) -> dict[str, str]:
    """Each job's part of a workflow (the lines under `jobs:`, two spaces in)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):[ \t]*\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


class NodeVersionTests(unittest.TestCase):
    def test_every_job_that_runs_node_pins_one_with_node_sqlite(self) -> None:
        # The worker tests use node:sqlite (Node 22.13 or newer without a flag), and the
        # Python tests run them: a job with node, npm, npx or the tests pins its Node.
        self.assertGreaterEqual(tuple(int(n) for n in NODE.split(".")), (22, 13, 0))
        checked = 0
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for name, job in jobs(path.read_text(encoding="utf-8")).items():
                runs = "\n".join(line for line in job.splitlines() if not line.lstrip().startswith("#"))
                if not re.search(r"\b(node|npm|npx)\b|unittest", runs):
                    continue
                checked += 1
                where = f"{path.name}: {name}"
                self.assertIn("uses: actions/setup-node@", runs, where)
                self.assertIn(f"node-version: '{NODE}'", runs, where)
                first = re.search(r"^(?!\s*(- )?uses:).*(\b(npm|npx|unittest)\b|\bnode )", runs, re.M)
                self.assertIsNotNone(first, where)
                self.assertLess(runs.index("actions/setup-node@"), first.start(), where)   # before it's used
        self.assertGreaterEqual(checked, 4)   # tests, the app, commands, the server


class ScriptTests(unittest.TestCase):
    def test_the_scripts_a_release_runs_all_start(self) -> None:
        # One took a function from another that wasn't there any more (2026-12-29): only GitHub noticed.
        sys.path.insert(0, str(ROOT / "scripts"))
        for name in ("release", "ship", "full_run", "test_on_github", "test_all", "release_tools"):
            importlib.import_module(name)


class FromGitHubTests(unittest.TestCase):
    @staticmethod
    def needs(job: str) -> set[str]:
        got = re.search(r"^    needs: \[?([\w, ]+)\]?$", job, re.M)
        return set(got.group(1).split(", ")) if got else set()

    def test_a_release_is_one_run_in_the_right_order(self) -> None:
        text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        flow = jobs(text)
        self.assertRegex(text, r"(?m)^name: Release$")
        self.assertNotRegex(text, r"(?m)^  push:|refs/tags/v|github\.ref_name")   # (a tag starts nothing: it's all in here)
        for job, after in (("tests", "ready"), ("main", "tests"), ("server", "main"), ("commands", "main"), ("online", "server"), ("online", "commands"), ("app", "online"),
                           ("publish", "app"), ("addon_tags", "publish"), ("addon", "addon_tags"), ("addon_publish", "addon")):
            self.assertIn(after, self.needs(flow[job]), job)
        self.assertEqual(self.needs(flow["done"]), set(flow) - {"done"})
        self.assertIn("ship.py plan", flow["ready"])
        self.assertIn("uses: ./.github/workflows/tests.yml", flow["tests"])
        for job in ("main", "app"):   # (nothing without them, not even with a job before it skipped)
            self.assertIn("needs.tests.result == 'success'", flow[job], job)
        self.assertLess(flow["online"].index("ship.py server"), flow["online"].index("release.py tag stable"))
        self.assertIn("release.py verify", flow["done"])

    def test_nothing_goes_out_when_its_only_tried(self) -> None:
        flow = jobs((WORKFLOWS / "release.yml").read_text(encoding="utf-8"))
        for job in ("main", "publish"):
            self.assertRegex(flow[job], r"(?m)^    if: .*inputs\.dry_run != true", job)
        for job, before in (("server", "main"), ("commands", "main"), ("online", "main"), ("addon_tags", "online"), ("addon", "addon_tags"), ("addon_publish", "addon")):
            self.assertIn(f"needs.{before}.result == 'success'", flow[job], job)

    def test_every_job_and_step_says_what_it_does(self) -> None:
        for name in ("release.yml", "tests.yml", "deploy_server.yml", "register_commands.yml"):
            for job, text in jobs((WORKFLOWS / name).read_text(encoding="utf-8")).items():
                self.assertRegex(text, r"(?m)^    name: [^${]+$", f"{name}: {job}")   # (a skipped job shows ${{ }} as it is)
                for step in re.findall(r"(?m)^      - (.*)$", text.split("    steps:\n")[-1]):
                    self.assertTrue(step.startswith("name: "), f"{name}, {job}: {step}")

    def test_what_a_release_runs_is_the_released_commit(self) -> None:
        flow = jobs((WORKFLOWS / "release.yml").read_text(encoding="utf-8"))
        for job, text in flow.items():
            if job != "ready":   # (it finds out which one that is)
                self.assertEqual(text.count("actions/checkout@"), text.count("ref: ${{ needs.ready.outputs.commit }}"), job)
        for name in ("tests.yml", "deploy_server.yml", "register_commands.yml"):
            text = (WORKFLOWS / name).read_text(encoding="utf-8")
            self.assertEqual(text.count("actions/checkout@"), text.count("ref: ${{ env.COMMIT || github.sha }}"), name)
        self.assertIn("&& github.run_id ||", (WORKFLOWS / "tests.yml").read_text(encoding="utf-8"))   # (a push never cancels a release's tests)

    def test_typed_inputs_only_reach_a_script_through_env(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("run-name: "):
                    continue   # (only what the run is called)
                if "${{ inputs." in line or "${{ github.event.inputs." in line:
                    self.assertRegex(line, r"^\s+[A-Z_]+: \$\{\{ (github\.event\.)?inputs\.\w+ \}\}", path.name)

    def test_the_helper_is_tested_then_deployed_with_the_cloudflare_token(self) -> None:
        text = (WORKFLOWS / "deploy_server.yml").read_text(encoding="utf-8")
        self.assertIn("CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}", text)
        self.assertIn("CLOUDFLARE_ACCOUNT_ID: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}", text)
        self.assertNotRegex(text, r"npx (--yes )?wrangler(?!@\d)")          # wrangler's version pinned
        self.assertLess(text.index("tests/worker_*.mjs"), text.index("wrangler@"))
        self.assertLess(text.index("d1 execute"), text.index("wrangler@4.109.0 deploy"))
        self.assertNotIn("workers.dev", text)
        schema = (ROOT / "cloudflare" / "schema.sql").read_text(encoding="utf-8")
        made = re.findall(r"^\s*CREATE\b[^\n]*", schema, re.M | re.I)
        self.assertTrue(made)
        for line in made:
            self.assertIn("IF NOT EXISTS", line.upper(), line)                 # applied on every deploy
        self.assertNotRegex(schema, r"(?im)^\s*(ALTER|DROP|DELETE|UPDATE|INSERT)\b")


if __name__ == "__main__":
    unittest.main()
