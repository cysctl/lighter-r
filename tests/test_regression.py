"""
Tests for the A/B regression suite in tools/regression.py

The regression suite is our evidence that the search algorithm is left
untouched. These tests are the evidence that the suite itself works. They
come in two groups.

    Unit tests:     Fast checks of single functions. They need git but no
                    compiler and finish in about a second.

    Mutation Tests: Deliberately broken copies of the tool must make the
                    suite fail. They need g++ and take a few minutes, so
                    they only run when LIGHTER_MUTATION_TESTS is set to 1.

Run them inside the Docker image from the root of the repository.

    python3 -m unittest discover -s tests -v
    LIGHTER_MUTATION_TESTS=1 python3 -m unittest discover -s tests -v
"""

from __future__ import annotations
import unittest.async_case

import contextlib
import dataclasses
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import regression  #  ty: ignore[unresolved-import]

RunResult = regression.RunResult


def result(**changes) -> RunResult:
    """A small run result that tests can change one files at a time."""
    base = RunResult(0, b"a\nb\n", b"", {"x.c": b"1\n"}, 0.0)
    return dataclasses.replace(base, **changes)


def quiet():
    """Hide the PASS and FAIL lines that the suite prints while testing it."""
    return contextlib.redirect_stdout(io.StringIO())


def scenario(name: str) -> regression.Scenario:
    """Return the scenario with the given name."""
    return next(s for s in regression.SCENARIOS if s.name == name)


def git(cwd: Path, *args: str) -> str:
    """Run git in the given directory and return its output as text."""
    proc = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    )
    return proc.stdout


def clone_repository(target: Path) -> Path:
    """
    Make a private copy of the repository for tests that change files.

    The copy holds the committed history and the tag. The files of the
    working tree are copied over it, so uncommitted changes are tested as
    well.
    """
    git(REPO, "clone", "--quiet", "--no-hardlinks", str(REPO), str(target))
    names = git(REPO, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for name in names.split("\0"):
        if name and (REPO / name).is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / name, target / name)
    return target


def edit(path: Path, old: str, new: str) -> None:
    """
    Replace one exact piece of text in a file.

    The text must appear exactly once. If the source code changes one day,
    the test fails loudly instead of silently testing nothing.
    """
    text = path.read_text(errors="surrogateescape")
    if text.count(old) != 1:
        raise AssertionError(f"{old!r} must appear once in {path.name}")
    path.write_text(text.replace(old, new), errors="surrogateescape")


# Unit tests


class CompareTests(unittest.TestCase):
    """compare function must notice every kind of difference and nothing else."""

    def test_identical_runs_match(self):
        self.assertEqual(regression.compare(result(), result()), [])

    def test_exit_code_difference_is_found(self):
        problems = regression.compare(result(), result(exit_code=1))
        self.assertIn("Exit code differs", problems[0])

    def test_stdout_difference_is_found(self):
        problems = regression.compare(result(), result(stdout=b"a\nc\n"))
        self.assertEqual(problems[0], "Stdout differs")

    def test_stderr_difference_is_found(self):
        problems = regression.compare(result(), result(stderr=b"oops\n"))
        self.assertEqual(problems[0], "Stderr differs")

    def test_stderr_is_ignored_when_asked(self):
        other = result(stderr=b"oops\n")
        self.assertEqual(regression.compare(result(), other, with_stderr=False), [])

    def test_missing_file_is_found(self):
        problems = regression.compare(result(), result(files={}))
        self.assertEqual(problems[0], "Set of output files differs")

    def test_extra_file_is_found(self):
        files = {"x.c": b"1\n", "y.c": b""}
        problems = regression.compare(result(), result(files=files))
        self.assertEqual(problems[0], "Set of output files differs")

    def test_file_content_difference_is_found(self):
        problems = regression.compare(result(), result(files={"x.c": b"2\n"}))
        self.assertEqual(problems[0], "Content of x.c differs")

    def test_run_time_is_not_compared(self):
        self.assertEqual(regression.compare(result(), result(seconds=9.0)), [])


class FirstDifferenceTests(unittest.TestCase):
    """first_difference function must point at the right place."""

    def test_reports_the_first_different_line(self):
        lines = regression.first_difference(b"a\nb\nc\n", b"a\nx\ny\n")
        self.assertIn("line 2", lines[0])

    def test_reports_a_different_line_count(self):
        lines = regression.first_difference(b"a\n", b"a\nb\n")
        self.assertIn("Line count differs", lines[0])

    def test_reports_a_missing_final_newline(self):
        lines = regression.first_difference(b"a\n", b"a")
        self.assertIn("bytes differ", lines[0])


class CnotOrderTests(unittest.TestCase):
    """standard_cnot_order must change the CNOT order and nothing else."""

    def convert(self, line: bytes) -> bytes:
        converted = regression.standard_cnot_order(result(files={"x.c": line}))
        return converted.files["x.c"]

    def test_target_moves_to_the_end(self):
        self.assertEqual(
            self.convert(b"a\nF[2] = CNOT1(F[2], F[0]);\nb\n"),
            b"a\nF[2] = CNOT1(F[0], F[2]);\nb\n",
        )

    def test_standard_order_is_kept(self):
        line = b"F[2] = CNOT1(F[0], F[2]);\n"
        self.assertEqual(self.convert(line), line)

    def test_other_lines_are_kept(self):
        for line in (
            b"F[1] = X[2];\n",
            b"F[1] = RNOT1(F[1]);\n",
            b"F[1] = CCNOT2(F[2], F[0], F[1]);\n",
            b"F[0] = CCCNOT2(F[1], F[2], F[3], F[0]);\n",
            b"F[0] = XOR2 (F[0], F[1]);\n",
        ):
            with self.subTest(line=line):
                self.assertEqual(self.convert(line), line)

    def test_only_files_are_changed(self):
        line = b"F[2] = CNOT1(F[2], F[0]);\n"
        original = result(stdout=line, stderr=line)
        self.assertEqual(regression.standard_cnot_order(original), original)

    def test_candidate_in_the_old_order_fails(self):
        old = result(files={"x.c": b"F[2] = CNOT1(F[2], F[0]);\n"})
        self.assertTrue(regression.compare(regression.standard_cnot_order(old), old))

    def test_wrong_control_is_still_found(self):
        old = result(files={"x.c": b"F[2] = CNOT1(F[2], F[0]);\n"})
        new = result(files={"x.c": b"F[2] = CNOT1(F[1], F[2]);\n"})
        self.assertTrue(regression.compare(regression.standard_cnot_order(old), new))


class ExpectationTests(unittest.TestCase):
    """check_expectation function must stop two empty runs from passing"""

    def test_matching_reference_passes(self):
        self.assertEqual(
            regression.check_expectation(scenario("present_gc"), result()), []
        )

    def test_wrong_exit_code_is_found(self):
        problems = regression.check_expectation(
            scenario("present_gc"), result(exit_code=3)
        )
        self.assertEqual(len(problems), 1)

    def test_missing_output_file_is_found(self):
        problems = regression.check_expectation(
            scenario("present_gc"), result(files={})
        )
        self.assertEqual(len(problems), 1)


class AsciiTests(unittest.TestCase):
    """non_ascii_lines function must find new non ASCII text at the right line."""

    def test_finds_a_letter_in_an_added_line(self):
        diff = (
            b"diff --git a/main.cpp b/main.cpp\n"
            b"--- a/main.cpp\n"
            b"+++ b/main.cpp\n"
            b"@@ -10,0 +11,2 @@\n"
            b"+plain line\n"
            b"+line with \xc4\xb1\n"
        )
        self.assertEqual(regression.non_ascii_lines(diff), [("main.cpp", 12)])

    def test_ignores_removed_lines(self):
        diff = (
            b"diff --git a/main.cpp b/main.cpp\n"
            b"--- a/main.cpp\n"
            b"+++ b/main.cpp\n"
            b"@@ -5 +5 @@\n"
            b"-J\xc3\xa9r\xc3\xa9my\n"
            b"+Jeremy\n"
        )
        self.assertEqual(regression.non_ascii_lines(diff), [])

    def test_content_that_looks_like_a_header_is_still_content(self):
        # The added line starts with "++ ", so git shows it as "+++ ". Only
        # the header tracking tells it apart from the name of a file.
        diff = (
            b"diff --git a/main.cpp b/main.cpp\n"
            b"--- a/main.cpp\n"
            b"+++ b/main.cpp\n"
            b"@@ -1,0 +2,2 @@\n"
            b"+++ \xc4\xb1\n"
            b"+ok \xc3\xa7\n"
        )
        self.assertEqual(
            regression.non_ascii_lines(diff), [("main.cpp", 2), ("main.cpp", 3)]
        )

    def test_counts_lines_per_hunk_and_per_file(self):
        diff = (
            b"diff --git a/a.py b/a.py\n"
            b"--- a/a.py\n"
            b"+++ b/a.py\n"
            b"@@ -1,0 +3 @@\n"
            b"+ok\n"
            b"@@ -9,0 +20,2 @@\n"
            b"+ok\n"
            b"+\xc4\xb1\n"
            b"diff --git a/b.py b/b.py\n"
            b"--- a/b.py\n"
            b"+++ b/b.py\n"
            b"@@ -0,0 +1 @@\n"
            b"+\xc3\xa7\n"
        )
        self.assertEqual(regression.non_ascii_lines(diff), [("a.py", 21), ("b.py", 1)])

    def test_ignores_deleted_files(self):
        diff = (
            b"diff --git a/old.c b/old.c\n"
            b"--- a/old.c\n"
            b"+++ /dev/null\n"
            b"@@ -1 +0,0 @@\n"
            b"-\xc4\xb1\n"
        )
        self.assertEqual(regression.non_ascii_lines(diff), [])


class ScenarioTests(unittest.TestCase):
    """The scenario table and the command lines built from it."""

    def test_names_are_unique(self):
        names = [s.name for s in regression.SCENARIOS]
        self.assertEqual(len(names), len(set(names)))

    def test_every_argument_is_text(self):
        for s in regression.SCENARIOS:
            for argument in s.command(Path("/build")):
                self.assertIsInstance(argument, str, s.name)

    def test_every_run_uses_one_thread(self):
        for s in regression.SCENARIOS:
            args = s.command(Path("/build"))
            self.assertEqual(args[args.index("-p") + 1], "1", s.name)

    def test_label_comes_after_target_by_default(self):
        args = scenario("present_gc").command(Path("/build"))
        self.assertLess(args.index("-o"), args.index("-s"))

    def test_label_comes_first_when_asked(self):
        args = scenario("present_label_first").command(Path("/build"))
        self.assertLess(args.index("-s"), args.index("-o"))

    def test_reversible_flag_follows_the_scenario(self):
        for s in regression.SCENARIOS:
            args = s.command(Path("/build"))
            self.assertEqual("-q" in args, s.reversible, s.name)

    def test_library_comes_from_the_build_root(self):
        args = scenario("present_gc").command(Path("/build"))
        self.assertEqual(args[args.index("-f") + 1], "/build/libraries/NCT_gc.conf")

    def test_every_library_exists(self):
        for s in regression.SCENARIOS:
            self.assertTrue((REPO / "libraries" / s.library).is_file(), s.name)

    def test_quick_subset_is_not_empty(self):
        self.assertTrue(any(s.quick for s in regression.SCENARIOS))

    def test_new_flags_go_to_the_candidate_only(self):
        s = scenario("present_first_only")
        self.assertNotIn("--first-only", s.command(Path("/build")))
        args = s.command(Path("/build"), with_new_flags=True)
        self.assertEqual(args[-1], "--first-only")

    def test_every_check_is_known(self):
        for s in regression.SCENARIOS:
            self.assertIn(s.check, regression.CHECKS, s.name)

    def test_mode_a_scenarios_have_no_new_flags(self):
        for s in regression.SCENARIOS:
            if s.check == "same":
                self.assertEqual(s.new_flags, (), s.name)


class FirstOnlyTests(unittest.TestCase):
    """The --first-only rule must accept a clean stop and nothing else."""

    REF = RunResult(
        0,
        b"From\nGenerating implementation 0\n(cost : 600 + 500 -> 11GE)\n"
        b"Generating implementation 1\n(cost : 500 + 500 -> 10GE)\n",
        b"sh: 1: notify-send: not found\n",
        {"impl_A_0.c": b"first\n", "impl_A_1.c": b"second\n"},
        0.0,
    )
    GOOD = RunResult(
        0,
        b"From\nGenerating implementation 0\n(cost : 600 + 500 -> 11GE)\n",
        b"",
        {"impl_A_0.c": b"first\n"},
        0.0,
    )

    def check(self, **changes) -> list:
        new = dataclasses.replace(self.GOOD, **changes)
        return regression.compare_first_only(self.REF, new)

    def test_clean_stop_passes(self):
        self.assertEqual(self.check(), [])

    def test_second_circuit_fails(self):
        self.assertTrue(self.check(files=self.REF.files))

    def test_extra_stdout_fails(self):
        self.assertTrue(self.check(stdout=self.REF.stdout))

    def test_stderr_fails(self):
        self.assertTrue(self.check(stderr=self.REF.stderr))

    def test_nonzero_exit_fails(self):
        self.assertTrue(self.check(exit_code=1))

    def test_changed_first_circuit_fails(self):
        self.assertTrue(self.check(files={"impl_A_0.c": b"other\n"}))


class MetricsHeaderTests(unittest.TestCase):
    """The --metrics rules must accept a sound header and nothing else."""

    NAME = "implementation_PRESENT_0.c"
    BODY = (
        b"// from : 00FF 0F0F 3333 5555 \n"
        b"//to : 9B70 E16C 32E5 59A6 \n"
        b"// Cost : 11\n"
        b"// Logic Library : NCT_gc\n"
    )

    def header(self, **changes) -> bytes:
        fields = {
            "Format version": "1",
            "Algorithm": "PRESENT",
            "LUT": "C56B90AD3EF84712",
            "Bit-sliced": "9B70 E16C 32E5 59A6",
            "Parity": "even",
            "Diff. Uniformity": "4",
            "Linearity": "8",
            "Algebraic Degree": "3",
            "Library": "NCT_gc",
            "Result": "FOUND",
            "Reason": "-",
            "Meeting split": "start 600 + target 500",
            "Nodes total": "3849110",
            "Wall time (s)": "5.682",
            "CPU time (s)": "5.634",
            "Peak RSS (KiB)": "393320",
            "Threads": "1",
            "Command line": "non-lin-search -q -o C56B90AD3EF84712 --metrics",
            "Build": "commit 306d8838d5db, g++ 13.3.0",
            "Date (UTC)": "2026-10-04T15:22:02Z",
        }
        fields.update(changes)
        lines = "".join(f"// {key} : {value}\n" for key, value in fields.items())
        return regression.HEADER_BEGIN + lines.encode() + regression.HEADER_END

    def check(self, **changes) -> list:
        fields, body = regression.split_header(self.header(**changes) + self.BODY)
        return regression.check_header(self.NAME, fields, body)

    def test_split_returns_the_original_body(self):
        fields, body = regression.split_header(self.header() + self.BODY)
        self.assertEqual(body, self.BODY)
        self.assertEqual(fields["Bit-sliced"], "9B70 E16C 32E5 59A6")

    def test_file_without_header_is_reported(self):
        fields, body = regression.split_header(self.BODY)
        self.assertIsNone(fields)
        self.assertTrue(regression.check_header(self.NAME, fields, body))

    def test_sound_header_passes(self):
        self.assertEqual(self.check(), [])

    def test_wrong_algorithm_fails(self):
        self.assertTrue(self.check(Algorithm="GIFT"))

    def test_wrong_lut_fails(self):
        self.assertTrue(self.check(LUT="0123456789ABCDEF"))

    def test_wrong_library_fails(self):
        self.assertTrue(self.check(Library="NCT_qc"))

    def test_wrong_node_count_fails(self):
        self.assertTrue(self.check(**{"Nodes total": "3849111"}))

    def test_meeting_split_must_match_the_cost_line(self):
        self.assertTrue(self.check(**{"Meeting split": "start 500 + target 500"}))

    def test_malformed_meeting_split_fails(self):
        self.assertTrue(self.check(**{"Meeting split": "600 + 500"}))

    def test_wrong_parity_fails(self):
        self.assertTrue(self.check(Parity="odd"))

    def test_wrong_linearity_fails(self):
        self.assertTrue(self.check(Linearity="4"))

    def test_wrong_algebraic_degree_fails(self):
        self.assertTrue(self.check(**{"Algebraic Degree": "2"}))

    def test_reason_on_a_found_circuit_fails(self):
        self.assertTrue(self.check(Reason="cost limit"))

    def test_wrong_thread_count_fails(self):
        self.assertTrue(self.check(Threads="2"))

    def test_malformed_resource_field_fails(self):
        self.assertTrue(self.check(**{"Peak RSS (KiB)": "lots"}))

    def test_malformed_date_fails(self):
        self.assertTrue(self.check(**{"Date (UTC)": "yesterday"}))

    def test_program_folder_in_command_line_fails(self):
        command = "/work/non-lin-search -q -o C56B90AD3EF84712 --metrics"
        self.assertTrue(self.check(**{"Command line": command}))

    def test_missing_resource_field_fails(self):
        fields, body = regression.split_header(self.header() + self.BODY)
        del fields["Wall time (s)"]
        self.assertTrue(regression.check_header(self.NAME, fields, body))

    def test_only_the_header_may_differ(self):
        ref = result(files={self.NAME: self.BODY})
        new = result(files={self.NAME: self.header() + self.BODY})
        self.assertEqual(regression.compare_metrics(ref, new), [])
        changed = result(files={self.NAME: self.header() + self.BODY + b"x\n"})
        self.assertTrue(regression.compare_metrics(ref, changed))


class OutputsFolderTests(unittest.TestCase):
    """With an outputs folder only the place of the circuit files changes."""

    REF = result(files={"impl_A_0.c": b"first\n"})

    def test_files_inside_outputs_pass(self):
        new = result(files={"outputs/impl_A_0.c": b"first\n"})
        self.assertEqual(regression.compare_outputs_folder(self.REF, new), [])

    def test_file_outside_outputs_fails(self):
        self.assertTrue(regression.compare_outputs_folder(self.REF, self.REF))

    def test_changed_file_inside_outputs_fails(self):
        new = result(files={"outputs/impl_A_0.c": b"other\n"})
        self.assertTrue(regression.compare_outputs_folder(self.REF, new))


class NaRecordTests(unittest.TestCase):
    """The N/A rules must accept one sound record and nothing else."""

    NAME = "implementation_ODD_NA.c"
    REF = result(files={})

    def record(self, **changes) -> bytes:
        fields = {
            "Format version": "1",
            "Algorithm": "ODD",
            "LUT": "5C6B90AD3EF84712",
            "Bit-sliced": "5B70 E16C 32E5 99A6",
            "Parity": "odd",
            "Diff. Uniformity": "6",
            "Linearity": "12",
            "Algebraic Degree": "3",
            "Library": "NCT_gc",
            "Result": "N/A",
            "Reason": "node limit",
            "Meeting split": "-",
            "Nodes total": "8333333",
            "Wall time (s)": "17.332",
            "CPU time (s)": "17.133",
            "Peak RSS (KiB)": "1145440",
            "Threads": "1",
            "Command line": "non-lin-search -q -o 5C6B90AD3EF84712 -s ODD --metrics",
            "Build": "commit 35f0d675248c, g++ 13.3.0",
            "Date (UTC)": "2026-10-04T19:48:53Z",
        }
        fields.update(changes)
        lines = "".join(f"// {key} : {value}\n" for key, value in fields.items())
        return regression.HEADER_BEGIN + lines.encode() + regression.HEADER_END

    def check(self, exit_code=12, **changes) -> list:
        new = result(exit_code=exit_code, files={self.NAME: self.record(**changes)})
        return regression.compare_na_node_limit(self.REF, new)

    def test_sound_record_passes(self):
        self.assertEqual(self.check(), [])

    def test_wrong_exit_code_fails(self):
        self.assertTrue(self.check(exit_code=13))

    def test_wrong_reason_fails(self):
        self.assertTrue(self.check(Reason="cost limit"))

    def test_wrong_node_count_fails(self):
        self.assertTrue(self.check(**{"Nodes total": "8333334"}))

    def test_wrong_differential_uniformity_fails(self):
        self.assertTrue(self.check(**{"Diff. Uniformity": "4"}))

    def test_missing_record_fails(self):
        new = result(exit_code=12, files={})
        self.assertTrue(regression.compare_na_node_limit(self.REF, new))

    def test_lines_after_the_record_fail(self):
        data = self.record() + b"F[0] = X[0];\n"
        new = result(exit_code=12, files={self.NAME: data})
        self.assertTrue(regression.compare_na_node_limit(self.REF, new))


class GoldenTests(unittest.TestCase):
    """Golden outputs must survive a round trip through the disk."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(regression, "GOLDEN_DIR", Path(self.folder.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.folder.cleanup)

    def test_round_trip_keeps_everything_but_stderr_and_time(self):
        original = result(stderr=b"noise\n", seconds=5.0)
        regression.write_golden(scenario("present_gc"), original)
        loaded = regression.read_golden(scenario("present_gc"))
        self.assertEqual(loaded, result())

    def test_missing_golden_is_none(self):
        self.assertIsNone(regression.read_golden(scenario("gift_gc")))

    def test_rewriting_removes_old_files(self):
        regression.write_golden(scenario("present_gc"), result())
        regression.write_golden(scenario("present_gc"), result(files={"y.c": b"2\n"}))
        loaded = regression.read_golden(scenario("present_gc"))
        self.assertEqual(sorted(loaded.files), ["y.c"])


class DeterminismTests(unittest.TestCase):
    """check_determinism must count a difference as a failure."""

    def check(self, first: RunResult, second: RunResult) -> int:
        with (
            mock.patch.object(regression, "run_tool", side_effect=[first, second]),
            quiet(),
        ):
            return regression.check_determinism(scenario("present_gc"), None)

    def test_equal_runs_pass(self):
        self.assertEqual(self.check(result(), result()), 0)

    def test_different_runs_fail(self):
        self.assertEqual(self.check(result(), result(stdout=b"x\n")), 1)


class ReportTests(unittest.TestCase):
    """report must turn every kind of problem into a failure."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(
            regression, "GOLDEN_DIR", Path(self.folder.name) / "golden"
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.folder.cleanup)

    def report(self, name: str, ref, new) -> int:
        with quiet():
            return regression.report(scenario(name), ref, new)

    def test_equal_runs_pass(self):
        self.assertEqual(self.report("present_gc", result(), result()), 0)

    def test_candidate_difference_fails(self):
        self.assertEqual(self.report("present_gc", result(), result(stdout=b"x\n")), 1)

    def test_timeout_fails(self):
        self.assertEqual(self.report("present_gc", None, None), 1)

    def test_unexpected_reference_fails(self):
        empty = result(files={})
        self.assertEqual(self.report("present_gc", empty, empty), 1)

    def test_golden_difference_fails(self):
        regression.write_golden(scenario("present_gc"), result(stdout=b"x\n"))
        self.assertEqual(self.report("present_gc", result(), result()), 1)

    def test_missing_golden_fails_once_goldens_exist(self):
        regression.GOLDEN_DIR.mkdir()
        self.assertEqual(self.report("present_gc", result(), result()), 1)

    def test_missing_golden_passes_before_goldens_exist(self):
        self.assertEqual(self.report("present_gc", result(), result()), 0)

    def test_mode_b_uses_its_own_rule(self):
        ref = result(stdout=b"a\n(cost : 1)\nb\n", files={"x_0.c": b"1\n"})
        new = result(stdout=b"a\n(cost : 1)\n", files={"x_0.c": b"1\n"})
        self.assertEqual(self.report("present_first_only", ref, new), 0)
        self.assertEqual(self.report("present_first_only", ref, ref), 1)


class SelectTests(unittest.TestCase):
    """select must honour the quick and only options."""

    def select(self, quick=False, only=None) -> list:
        args = mock.Mock(quick=quick, only=only)
        return [s.name for s in regression.select(args)]

    def test_everything_by_default(self):
        self.assertEqual(len(self.select()), len(regression.SCENARIOS))

    def test_quick_keeps_only_quick_scenarios(self):
        expected = [s.name for s in regression.SCENARIOS if s.quick]
        self.assertEqual(self.select(quick=True), expected)

    def test_only_matches_part_of_the_name(self):
        self.assertEqual(self.select(only="classic"), ["present_classic"])

    def test_unknown_name_selects_nothing(self):
        self.assertEqual(self.select(only="no_such_scenario"), [])


class GuardTests(unittest.TestCase):
    """The guards must notice changes in a private copy of the repository."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.copy = clone_repository(Path(self.folder.name) / "repo")
        patcher = mock.patch.object(regression, "REPO", self.copy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_clean_copy_passes_every_guard(self):
        self.assertEqual(regression.check_reference_tag(), [])
        self.assertEqual(regression.check_protected_files(), [])
        self.assertEqual(regression.check_ascii(), [])

    def test_changed_algorithm_file_is_found(self):
        edit(self.copy / "mitm.cpp", "long nodes_cmp = 0;", "long nodes_cmp = 0; ")
        self.assertEqual(
            regression.check_protected_files(), ["Protected file changed mitm.cpp"]
        )

    def test_changed_cost_library_is_found(self):
        edit(
            self.copy / "libraries" / "NCT_gc.conf",
            "cnot1_cost=1.00",
            "cnot1_cost=1.01",
        )
        self.assertEqual(
            regression.check_protected_files(),
            ["Protected file changed libraries/NCT_gc.conf"],
        )

    def test_missing_approved_edit_is_found(self):
        edit(self.copy / "string_bool_op.cpp", ", operation == CNOT1);", ");")
        self.assertEqual(
            regression.check_protected_files(),
            ["Protected file changed string_bool_op.cpp"],
        )

    def test_extra_change_next_to_an_approved_edit_is_found(self):
        edit(
            self.copy / "string_bool_op.cpp",
            ", operation == CNOT1);",
            ", operation == CNOT1); ",
        )
        self.assertEqual(
            regression.check_protected_files(),
            ["Protected file changed string_bool_op.cpp"],
        )

    def test_changed_free_file_is_not_a_protected_change(self):
        edit(
            self.copy / "main.cpp",
            "int main(int argc, char *argv[])",
            "int main(int argc, char **argv)",
        )
        self.assertEqual(regression.check_protected_files(), [])

    def test_moved_tag_is_found(self):
        git(self.copy, "tag", "--force", regression.REFERENCE_TAG, "HEAD")
        self.assertNotEqual(regression.check_reference_tag(), [])

    def test_non_ascii_in_new_file_is_found(self):
        (self.copy / "note.py").write_bytes(b"ok\nbad \xc4\xb1\n")
        self.assertEqual(regression.check_ascii(), ["Non ASCII text in note.py line 2"])

    def test_non_ascii_in_changed_file_is_found(self):
        edit(
            self.copy / "Makefile",
            "EXEC=non-lin-search",
            "EXEC=non-lin-search\n# \u0131",
        )
        self.assertEqual(len(regression.check_ascii()), 1)

    def test_old_accented_names_are_allowed(self):
        # main.cpp starts with the name of an original author that has
        # accented letters. Editing another line must not report it.
        edit(
            self.copy / "main.cpp",
            "int main(int argc, char *argv[])",
            "int main(int argc, char **argv)",
        )
        self.assertEqual(regression.check_ascii(), [])


# Mutation tests


@unittest.skipUnless(
    os.environ.get("LIGHTER_MUTATION_TESTS") == "1",
    "set LIGHTER_MUTATION_TESTS=1 to run the mutation tests",
)
class MutationTests(unittest.TestCase):
    """
    Every mutant is a copy of the repository with one deliberate change.

    The regression suite is run on the mutant and must fail with the expected
    message. A copy without any change must pass, which shows that the
    failures come from the mutations and not from the environment.
    """

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.copy = clone_repository(Path(self.folder.name) / "repo")

        # Reuse the reference build of the real repository when it exists.
        for cached in (REPO / ".regression").glob("reference-*"):
            shutil.copytree(cached, self.copy / ".regression" / cached.name)

    def run_suite(self, only: str) -> subprocess.CompletedProcess:
        """Run the regression suite of the copy on the chosen scenarios."""
        return subprocess.run(
            [sys.executable, "tools/regression.py", "--only", only],
            cwd=self.copy,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_fails(self, only: str, message: str) -> str:
        """The suite must fail and its report must contain the message."""
        proc = self.run_suite(only)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn(message, proc.stdout)
        return proc.stdout

    def test_unmodified_copy_passes(self):
        proc = self.run_suite("gift_gc")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_extra_output_line_is_caught(self):
        edit(
            self.copy / "main.cpp",
            '  cout << "\\nFrom : "',
            '  cout << "mutant" << endl;\n  cout << "\\nFrom : "',
        )
        self.assert_fails("present_ram_overflow", "Stdout differs")

    def test_changed_cost_line_in_the_output_file_is_caught(self):
        edit(self.copy / "impl_info.cpp", 'impl << "// Cost : "', 'impl << "// Cost: "')
        self.assert_fails("gift_gc", "Content of implementation_GIFT_0.c")

    def test_changed_file_name_is_caught(self):
        edit(
            self.copy / "impl_info.cpp",
            'output_path("implementation"',
            'output_path("implementaton"',
        )
        self.assert_fails("gift_gc", "Set of output files differs")

    def test_same_cost_but_different_circuit_is_caught(self):
        # Trying the gates in reverse order still finds an 11 gate circuit
        # for PRESENT, so stdout stays the same. Only the circuit differs.
        edit(
            self.copy / "main.cpp",
            "  sort(b.begin(), b.end());\n",
            "  sort(b.begin(), b.end());\n  reverse(b.begin(), b.end());\n",
        )
        output = self.assert_fails(
            "present_gc", "Content of implementation_PRESENT_0.c"
        )
        self.assertNotIn("Stdout differs", output)

    def test_change_in_an_algorithm_file_is_caught(self):
        edit(self.copy / "mitm.cpp", "long nodes_cmp = 0;", "long nodes_cmp = 0; ")
        self.assert_fails("present_ram_overflow", "Protected file changed mitm.cpp")

    def test_old_cnot_order_is_caught(self):
        edit(self.copy / "string_bool_op.cpp", ", operation == CNOT1);", ");")
        self.assert_fails("gift_gc", "Content of implementation_GIFT_0.c")

    def test_ignored_outputs_folder_is_caught(self):
        edit(self.copy / "metrics.cpp", 'return "outputs/" + name;', "return name;")
        self.assert_fails("present_outputs_folder", "is not inside outputs")

    def test_wrong_na_exit_code_is_caught(self):
        edit(
            self.copy / "metrics.cpp",
            "bool node_limit = nodes_cmp == max_nodes;",
            "bool node_limit = true;",
        )
        self.assert_fails("present_na_cost_limit", "Exit code is 12, expected 13")

    def test_wrong_parity_in_the_header_is_caught(self):
        edit(self.copy / "metrics.cpp", '? "even" : "odd"', '? "odd" : "even"')
        self.assert_fails("present_metrics", "Parity is")

    def test_first_only_that_never_stops_is_caught(self):
        edit(self.copy / "metrics.cpp", "if (!first_only) return;", "return;")
        self.assert_fails("present_first_only", "Stderr differs")

    def test_wrong_node_count_in_the_header_is_caught(self):
        edit(self.copy / "metrics.cpp", "<< nodes_cmp <<", "<< nodes_cmp + 1 <<")
        self.assert_fails("present_metrics", "Nodes total is")

    def test_change_without_visible_effect_is_caught_by_the_guard(self):
        # Stopping one round earlier gives the same output for GIFT, because
        # its first circuit is already optimal. No output comparison can see
        # this change. Only the guard on the algorithm files catches it.
        edit(
            self.copy / "mitm.cpp",
            "if(2*count_list > shortest_path)",
            "if(2*count_list >= shortest_path)",
        )
        output = self.assert_fails("gift_gc", "Protected file changed mitm.cpp")
        self.assertIn("[PASS] gift_gc", output)


if __name__ == "__main__":
    unittest.main()
