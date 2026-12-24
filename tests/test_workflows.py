"""The GitHub workflows: release order, the release list pushed to GD Quiet's helper, the pinned
Node, releasing and deploying from GitHub."""

from __future__ import annotations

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
        self.assertGreaterEqual(checked, 6)   # tests, the app, add-ons, commands, release, deploy


class FromGitHubTests(unittest.TestCase):
    def test_the_release_tags_are_pushed_with_the_token(self) -> None:
        text = (WORKFLOWS / "release_from_github.yml").read_text(encoding="utf-8")
        self.assertIn("token: ${{ secrets.RELEASE_PUSH_TOKEN }}", text)   # GitHub's own starts no build
        self.assertIn("python scripts/release.py @what", text)
        self.assertIn("github.ref == 'refs/heads/main'", text)            # release.py pushes main
        self.assertIn("npm ci --prefix tests/page", text)

    def test_typed_inputs_only_reach_a_script_through_env(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for line in path.read_text(encoding="utf-8").splitlines():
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
