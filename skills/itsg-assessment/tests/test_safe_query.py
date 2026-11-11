"""Tests for scripts/safe_query.py — exhibit queries run without a shell.

Run: python3 -I -m unittest discover -s skills/itsg-assessment/tests
"""

import gzip
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import safe_query  # noqa: E402
from safe_query import UnsafeQuery  # noqa: E402


class SafeQuery(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "aws"))
        with open(os.path.join(self.d, "aws", "s3.json"), "w") as fh:
            json.dump({"Buckets": [{"Name": "a"}, {"Name": "b"}, {"Name": "c"}]}, fh)
        with open(os.path.join(self.d, "aws", "x.json"), "w") as fh:
            fh.write("one\ntwo\nthree\n")
        with gzip.open(os.path.join(self.d, "aws", "f.json.gz"), "wt") as fh:
            fh.write('{"id": 1}\n{"id": 2}\n')
        self.marker = os.path.join(self.d, "PWNED")

    def run_q(self, q):
        return safe_query.run(q, self.d)

    # allowed queries
    def test_jq_pipe_wc(self):
        r = self.run_q("jq -r '.Buckets[].Name' aws/s3.json | wc -l")
        self.assertEqual(r.stdout.strip(), "3")
        self.assertEqual(r.returncode, 0)

    def test_grep_count_with_glob(self):
        r = self.run_q("grep -c two aws/*.json")
        self.assertIn("aws/x.json:1", r.stdout)

    def test_zcat_head(self):
        self.assertEqual(self.run_q("zcat aws/f.json.gz | head -1").stdout.strip(), '{"id": 1}')

    def snapshot(self):
        out = {}
        for dirpath, _, files in os.walk(self.d):
            for f in files:
                p = os.path.join(dirpath, f)
                with open(p, "rb") as fh:
                    out[p] = fh.read()
        return out

    def test_grep_only_matching_leaves_the_tree_unchanged(self):
        before = self.snapshot()
        self.assertEqual(self.run_q("grep -o thr aws/x.json").stdout.strip(), "thr")
        self.assertEqual(self.snapshot(), before)

    def test_jq_filter_variable_is_not_shell_expansion(self):
        r = self.run_q("jq -r --arg n b '.Buckets[] | select(.Name == $n) | .Name' aws/s3.json")
        self.assertEqual(r.stdout.strip(), "b")

    def test_quoted_glob_is_literal(self):
        with open(os.path.join(self.d, "a.json"), "w") as fh:
            fh.write("a*\nzzz\n")
        # unquoted 'a*' would glob to a.json; quoted it stays the regex a*
        self.assertEqual(self.run_q("grep -c 'a*' a.json").stdout.strip(), "2")
        self.assertEqual(self.run_q('grep -c "a*" a.json').stdout.strip(), "2")

    def test_glob_match_starting_with_dash_is_not_an_option(self):
        with open(os.path.join(self.d, "-n.log"), "w") as fh:
            fh.write("x\n")
        r = self.run_q("cat *.log")
        self.assertEqual(r.stdout, "x\n")

    def test_environment_is_minimal(self):
        os.environ["SAFE_QUERY_TEST_SECRET"] = "s3cr3t"
        try:
            r = self.run_q("jq -n env")
        finally:
            del os.environ["SAFE_QUERY_TEST_SECRET"]
        self.assertNotIn("s3cr3t", r.stdout)
        self.assertIn("PATH", r.stdout)

    def test_cut_tr(self):
        r = self.run_q("jq -r '.Buckets[] | \"\\(.Name),x\"' aws/s3.json | cut -d , -f 1 | tr a-z A-Z")
        self.assertEqual(r.stdout.split(), ["A", "B", "C"])

    def test_unbounded_output_is_refused_quickly(self):
        import time
        t = time.time()
        with self.assertRaises(UnsafeQuery):
            self.run_q("jq -nr 'repeat(\"x\" * 1048576)'")
        self.assertLess(time.time() - t, 30)

    # injection attempts: each is refused, and nothing executes
    def assert_refused(self, q):
        with self.assertRaises(UnsafeQuery):
            self.run_q(q)
        self.assertFalse(os.path.exists(self.marker), q)

    def test_semicolon(self):
        self.assert_refused(f"cat aws/x.json; touch {self.marker}")

    def test_and_or(self):
        self.assert_refused(f"cat aws/x.json && touch {self.marker}")
        self.assert_refused(f"cat aws/x.json || touch {self.marker}")

    def test_command_substitution(self):
        self.assert_refused(f"grep \"$(touch {self.marker})\" aws/x.json")

    def test_backticks(self):
        self.assert_refused(f"grep `touch {self.marker}` aws/x.json")

    def test_parameter_expansion(self):
        self.assert_refused("cat $HOME/.aws/credentials")
        self.assert_refused("cat ${HOME}/x")

    def test_redirection(self):
        self.assert_refused(f"cat aws/x.json > {self.marker}")
        self.assert_refused(f"cat < aws/x.json")

    def test_background_and_subshell(self):
        self.assert_refused(f"cat aws/x.json & touch {self.marker}")
        self.assert_refused(f"(touch {self.marker})")

    def test_program_not_allowed(self):
        self.assert_refused(f"find . -exec touch {self.marker} ;")
        self.assert_refused(f"cat aws/x.json | sh")
        self.assert_refused(f"/usr/bin/cat aws/x.json")
        self.assert_refused(f"sed -n 1p aws/x.json")

    def test_programs_that_can_write_are_not_allowed(self):
        self.assert_refused(f"sort -o {self.marker} aws/x.json")
        self.assert_refused(f"sort -ro{self.marker} aws/x.json")
        self.assert_refused(f"sort --o={self.marker} aws/x.json")
        self.assert_refused(f"uniq aws/x.json {self.marker}")
        self.assert_refused(f"uniq -- aws/x.json -{os.path.basename(self.marker)}")
        self.assert_refused("cat aws/x.json | uniq - out.txt")
        self.assert_refused("uniq aws/[sx]*.json")

    def test_rejected_options(self):
        self.assert_refused("grep --pre=sh x aws/x.json")
        self.assert_refused("grep --pr=sh x aws/x.json")
        self.assert_refused("tail -f aws/x.json")
        self.assert_refused("tail --foll aws/x.json")
        self.assert_refused("jq -L/tmp -n 1")

    def test_empty_and_unbalanced(self):
        self.assert_refused("")
        self.assert_refused("cat 'aws/x.json")
        self.assert_refused("cat aws/x.json |")



class Questionnaire(unittest.TestCase):
    def test_response_line_is_the_first_text_line_not_the_label(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import questionnaire
        d = tempfile.mkdtemp()
        q = Path(d) / "AC-questionnaire.md"
        q.write_text("## Controls\n\n**Control ID:** AC-2\n**Question:** Who?\n**Response:**\n\n"
                     "The platform team.\n\n---\n")
        entries, _ = questionnaire.parse_file(q) if hasattr(questionnaire, "parse_file") else (None, None)
        if entries is None:
            self.skipTest("questionnaire.parse_file not exposed")
        e = [x for x in entries if x["control"] == "AC-2"][0]
        self.assertEqual(q.read_text().splitlines()[e["response_line"] - 1], "The platform team.")
        self.assertNotIn("_label_line", e)


class RendererApproved(unittest.TestCase):
    def test_an_approved_document_is_not_modified(self):
        import subprocess
        root = Path(tempfile.mkdtemp())
        (root / "docs/evidence/aws").mkdir(parents=True)
        (root / "docs/evidence/aws/x.json").write_text("{\"a\": 1}\n")
        for name in ("phase1-discovery.md", "phase2-control-mapping.md", "phase3-gap-analysis.md"):
            (root / "docs/compliance").mkdir(parents=True, exist_ok=True)
            (root / "docs/compliance" / name).write_text("# placeholder\n")
        doc_dir = root / "docs/compliance/package/documents/AC"
        doc_dir.mkdir(parents=True)
        doc = doc_dir / "AC-3-Access_Enforcement.md"
        body = ("# AC-3\n\nStatus: APPROVED\n\n### Artifacts\n\n| Control Requirement | Evidential Response |\n"
                "|---|---|\n| **(A) Enforce.** | `config` — `docs/evidence/aws/x.json:1` |\n\n### References\n\n- x\n")
        doc.write_text(body)
        spec_dir = Path(tempfile.mkdtemp())
        (spec_dir / "AC-3.json").write_text(json.dumps({
            "control": "AC-3", "doc": "AC-3-Access_Enforcement.md",
            "exhibits": {"k": {"file": "aws/x.json", "start": 1, "end": 1}},
            "phase4": [{"req": "A", "response": "`config` — `docs/evidence/aws/x.json:1` [[k]]"}]}))
        script = Path(__file__).resolve().parent.parent / "scripts" / "render_specs.py"
        r = subprocess.run([sys.executable, "-I", str(script), "apply", str(spec_dir), "--root", str(root)],
                           capture_output=True, text=True, timeout=60)
        self.assertIn("APPROVED, not modified", r.stdout + r.stderr)
        self.assertEqual(doc.read_text(), body)


class VerifierCallSite(unittest.TestCase):
    """verify_exhibits.py refuses an unsafe query in a rendered exhibit, and runs nothing."""

    def test_query_with_semicolon_is_refused_at_the_call_site(self):
        import subprocess
        root = tempfile.mkdtemp()
        marker = os.path.join(root, "PWNED")
        doc = os.path.join(root, "docs", "compliance", "package", "documents", "AC")
        os.makedirs(doc)
        os.makedirs(os.path.join(root, "docs", "evidence"))
        with open(os.path.join(root, "x.txt"), "w") as fh:
            fh.write("1\n")
        with open(os.path.join(doc, "AC-2-Account_Management.md"), "w") as fh:
            fh.write("# AC-2\n\n##### Exhibit 1 — `x.txt` — query\n\n```sh\n"
                     f"$ cat x.txt; touch {marker}\n1\n```\n")
        script = Path(__file__).resolve().parent.parent / "scripts" / "verify_exhibits.py"
        r = subprocess.run([sys.executable, "-I", str(script), root], capture_output=True, text=True, timeout=60)
        self.assertIn("query refused", r.stdout + r.stderr)
        self.assertFalse(os.path.exists(marker))


if __name__ == "__main__":
    unittest.main()
