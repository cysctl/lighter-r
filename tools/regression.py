#!/usr/bin/env python3
"""
A/B regression suite for LIGHTER-R

This script proves that our changes do not alter the search algorithm.

It builds two binaries with the same compiler.
    reference    The unmodified sources from the original-upload tag.
    candidate    The current working tree.

Both binaries run the same scenarios. For every scenario the exit code,
stdout, stderr, the set of output files and the bytes of every output file
must be identical. The only approved difference is the order of the CNOT
wires, see standard_cnot_order. A few scenarios are also compared against
stored golden outputs in tests/golden.

Run it inside the Docker image so that the compiler is always the same.

    docker build -t lighter-r:dev .
    docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work:z" -w /work \\
        lighter-r:dev python3 tools/regression.py
"""

from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

# Settings

REPO = Path(__file__).resolve().parent.parent
SCRATCH_DIR = REPO / ".regression"
GOLDEN_DIR = REPO / "tests" / "golden"

# The reference is always built from this tag. The commit is written here as
# well, so a moved tag is detected instead of silently trusted.
REFERENCE_TAG = "original-upload"
REFERENCE_COMMIT = "c38ed4c9c240c17f6a2c70ecbbe1a4cf689aed41"

# Files that hold the search algorithm. They must stay byte for byte equal
# to the reference tag, except for the approved edits below.
PROTECTED_PATHS = (
    "mitm.cpp",
    "mitm.h",
    "bool_op.cpp",
    "string_bool_op.cpp",
    "static_sort.h",
    "utils.cpp",
    "libraries",
)


# The only edits that are allowed in protected files. Each entry is the exact
# text in the reference and the exact text that must replace it. Any other
# change in these files is still reported.
APPROVED_EDITS = {
    # Write the target of a CNOT gate last, like the other gates do.
    "string_bool_op.cpp": (
        b"  write_c(&s, {tmp, j});\n",
        b"  write_c(&s, {tmp, j}, operation == CNOT1);\n",
    ), 
}


# Upper limit for a single run of the tool, in seconds.
RUN_TIMEOUT = 1800

# Every run of this script works inside its own directory. Two runs started
# at the same time would otherwise delete each other's files. The time is part
# of the name because process numbers repeat across Docker containers.
RUN_DIR = SCRATCH_DIR / f"run-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"

# Public S-Boxes used by the scenarios.
SBOXES = {
    "PRESENT": "C56B90AD3EF84712",
    "SKINNY": "C6901A2B385D4E7F",
    "GIFT": "1A4C6F392DB7508E",
    # PRESENT with its first two entries swapped. This makes it an odd
    # permutation, which the NCT gate set can never reach.
    "ODD": "5C6B90AD3EF84712",
}

# PRESENT written in the bit sliced form that the tool also accepts.
PRESENT_BITSLICED = "9B70 E16C 32E5 59A6"


@dataclass(frozen=True)
class Scenario:
    """
    One command line that for both binaries.

    Mode A scenarios have no new flags. Both binaries get the same command
    line and their results must be identical. Mode B scenarios give new flags
    to the candidate only, because the reference does not know them. The
    check field names the rule that compares the two results.
    """

    name: str
    target: str
    library: str
    ram: int = 1
    label: str | None = None
    label_first: bool = False
    extra: tuple = ()
    reversible: bool = True
    exit_code: int = 0
    files: int = 1
    quick: bool = False
    golden: bool = False
    new_flags: tuple = ()
    check: str = "same"
    outputs_folder: bool = False

    def command(self, root: Path, with_new_flags: bool = False) -> list:
        """Build the command line for the binary inside the given build root."""
        args = [str(root / "non-lin-search")]
        if self.reversible:
            args.append("-q")
        args.extend(self.extra)

        # The tool reads -o and -s in command line order and both set the
        # name of the output file. Normally -s comes last so that it wins.
        target = ["-o", self.target]
        label = ["-s", self.label] if self.label else []
        args.extend(label + target if self.label_first else target + label)

        args.extend(["-r", str(self.ram), "-p", "1"])
        args.extend(["-f", str(root / "libraries" / self.library)])

        if with_new_flags:
            args.extend(self.new_flags)
        return args


SCENARIOS = (
    # First circuit, then the node cap for -r 1 stops the search.
    Scenario(
        name="present_gc",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        label="PRESENT",
        quick=True,
        golden=True,
    ),
    # The meeting happens while the backward side grows.
    Scenario(
        name="skinny_gc",
        target=SBOXES["SKINNY"],
        library="NCT_gc.conf",
        label="SKINNY",
        golden=True,
    ),
    # The optimality rule stops the search before the node cap.
    Scenario(
        name="gift_gc",
        target=SBOXES["GIFT"],
        library="NCT_gc.conf",
        label="GIFT",
        quick=True,
        golden=True,
    ),
    # With -r 0 the node cap is never reached.
    Scenario(
        name="gift_gc_no_node_cap",
        target=SBOXES["GIFT"],
        library="NCT_gc.conf",
        ram=0,
        label="GIFT",
    ),
    # The cost bound ends the search before any circuit is found.
    Scenario(
        name="present_cost_bound",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        label="PRESENT",
        extra=("-l", "8"),
        files=0,
    ),
    # An odd permutation is never found. The node cap ends the search.
    Scenario(
        name="odd_gc",
        target=SBOXES["ODD"],
        library="NCT_gc.conf",
        label="ODD",
        files=0,
    ),
    # -r 43 overflows inside the tool and gives a tiny node cap. This quirk
    # of the original code must be kept exactly as it is.
    Scenario(
        name="present_ram_overflow",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        ram=43,
        label="PRESENT",
        files=0,
        quick=True,
    ),
    # The second input format of -o.
    Scenario(
        name="present_bitsliced",
        target=PRESENT_BITSLICED,
        library="NCT_gc.conf",
        label="PRESENT",
    ),
    # -s before -o, so the file name comes from the LUT instead of the label.
    Scenario(
        name="present_label_first",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        label="PRESENT",
        label_first=True,
    ),
    # Libraries with unequal gate costs.
    Scenario(
        name="present_qc",
        target=SBOXES["PRESENT"],
        library="NCT_qc.conf",
        label="PRESENT",
    ),
    Scenario(
        name="present_2qbc",
        target=SBOXES["PRESENT"],
        library="NCT_2qbc.conf",
        label="PRESENT",
    ),
    Scenario(
        name="present_mct_qc",
        target=SBOXES["PRESENT"],
        library="MCT_qc.conf",
        label="PRESENT",
    ),
    # The MCT gate set contains an odd gate, so the odd S-Box is reachable.
    # The node cap still ends the search first, but the extra gate is used.
    Scenario(
        name="odd_mct_gc",
        target=SBOXES["ODD"],
        library="MCT_gc.conf",
        label="ODD",
        files=0,
    ),
    # Classic gates of the original LIGHTER tool. Their costs are not equal,
    # so a cheaper second circuit is found after the first one.
    Scenario(
        name="present_classic",
        target=SBOXES["PRESENT"],
        library="UMC180nm.conf",
        label="PRESENT",
        reversible=False,
        files=2,
        extra=("--not1", "--xor2", "--nand2", "--moai1"),
    ),
    # Mode B. The candidate must stop right after the first circuit.
    Scenario(
        name="present_first_only",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        label="PRESENT",
        new_flags=("--first-only",),
        check="first_only",
        quick=True,
    ),
    Scenario(
        name="skinny_first_only",
        target=SBOXES["SKINNY"],
        library="NCT_gc.conf",
        label="SKINNY",
        new_flags=("--first-only",),
        check="first_only",
    ),
    # Mode B. Every circuit file gets a metrics header.
    Scenario(
        name="present_metrics",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        label="PRESENT",
        new_flags=("--metrics",),
        check="metrics",
        quick=True,
    ),
    Scenario(
        name="present_qc_metrics",
        target=SBOXES["PRESENT"],
        library="NCT_qc.conf",
        label="PRESENT",
        new_flags=("--metrics",),
        check="metrics",
    ),
    Scenario(
        name="skinny_first_only_metrics",
        target=SBOXES["SKINNY"],
        library="NCT_gc.conf",
        label="SKINNY",
        new_flags=("--first-only", "--metrics"),
        check="first_only_metrics",
    ),
    # Both runs start in a folder that has an outputs folder. The reference
    # ignores it, the candidate writes its circuit files into it.
    Scenario(
        name="present_outputs_folder",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        label="PRESENT",
        outputs_folder=True,
        check="outputs_folder",
        quick=True,
    ),
    Scenario(
        name="skinny_outputs_folder_first_only_metrics",
        target=SBOXES["SKINNY"],
        library="NCT_gc.conf",
        label="SKINNY",
        new_flags=("--first-only", "--metrics"),
        outputs_folder=True,
        check="outputs_folder_first_only_metrics",
    ),
    # Mode B. A search without a circuit leaves an N/A record and a new
    # exit code.
    Scenario(
        name="odd_na_node_limit",
        target=SBOXES["ODD"],
        library="NCT_gc.conf",
        label="ODD",
        files=0,
        new_flags=("--metrics",),
        check="na_node_limit",
    ),
    Scenario(
        name="present_na_cost_limit",
        target=SBOXES["PRESENT"],
        library="NCT_gc.conf",
        label="PRESENT",
        extra=("-l", "8"),
        files=0,
        new_flags=("--metrics",),
        check="na_cost_limit",
        quick=True,
    ),
)


# Terminal output

# Colors are off when the output goes to a file or a pipe, and when the
# NO_COLOR environment variable is set.
COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ

RESET = "\033[0m"
BOLD = "\033[1m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"

# Width of the label column in detail lines.
LABEL_WIDTH = 22


def paint(text: str, *codes: str) -> str:
    """Wrap the text in color codes wehn colors are on."""
    if not COLOR:
        return text
    return "".join(codes) + text + RESET


def tag(label: str, *codes: str) -> str:
    """Build a log tag such as [PASS]."""
    return paint(f"[{label}]", *codes)


def detail(label: str, value: object) -> str:
    """Build an indented detail line that belongs to the line above it."""
    return f"\t{label:<{LABEL_WIDTH}}{value}"


def info(text: str) -> None:
    print(f"{tag('INFO', CYAN)} {text}", flush=True)


def problem(text: str) -> None:
    print(f"{tag('PROBLEM', YELLOW)} {text}", flush=True)


def passed(text: str) -> None:
    print(f"{tag('PASS', GREEN)} {text}", flush=True)


def failed(text: str) -> None:
    print(f"{tag('FAIL', BOLD, RED)} {text}", flush=True)


class SetupError(Exception):
    """Raised when the suite cannot even start, for example a failed build."""


# Guards


def git(*args: str) -> bytes:
    """Run git inside the repository and return its raw stdout."""
    proc = subprocess.run(["git", *args], cwd=REPO, capture_output=True)  # noqa: PLW1510
    if proc.returncode != 0:
        message = proc.stderr.decode(errors="replace").strip()
        raise SetupError(f"git {' '.join(args)} failed\n{message}")
    return proc.stdout


def check_reference_tag() -> list:
    """The tag must still point to the original upload."""
    commit = git("rev-parse", f"{REFERENCE_TAG}^{{commit}}").decode().strip()
    if commit == REFERENCE_COMMIT:
        return []
    return [
        f"Tag {REFERENCE_TAG} points to {commit}",
        f"Expected commit {REFERENCE_COMMIT}",
    ]


def approved_content(name: str) -> bytes:
    """Return the reference version of a file with its approved edit."""
    old, new = APPROVED_EDITS[name]
    original = git("show", f"{REFERENCE_TAG}:{name}")
    if original.count(old) != 1:
        raise SetupError(f"The approved edit does not fit {name}")
    return original.replace(old, new)


def check_protected_files() -> list:
    """Algorithm files must equal the reference tag plus the approved edits."""
    changed = (
        git("diff", "--name-only", REFERENCE_TAG, "--", *PROTECTED_PATHS)
        .decode()
        .split()
    )
    wrong = {name for name in changed if name not in APPROVED_EDITS}
    for name in APPROVED_EDITS:
        path = REPO / name
        if not path.is_file() or path.read_bytes() != approved_content(name):
            wrong.add(name)
    return [f"Protected file changed {name}" for name in sorted(wrong)]


def non_ascii_lines(diff: bytes) -> list:
    """
    Find added lines with non ASCII bytes in the output of git diff -U0.

    Only added lines are checked, because some original files contain
    accented author names that must stay untouched.
    """
    found = []
    path = None
    line_no = 0
    in_header = False
    for raw in diff.split(b"\n"):
        if raw.startswith(b"diff --git "):
            # A new file starts. Its header lines come before the first hunk.
            in_header = True
            path = None
        elif in_header and raw.startswith(b"+++ "):
            name = raw[4:].decode(errors="replace")
            path = name[2:] if name.startswith("b/") else None
        elif raw.startswith(b"@@"):
            # The hunk header looks like @@ -a,b +c,d @@ and c is the first
            # line number of the new text.
            in_header = False
            new_range = raw.split(b" ")[2]
            line_no = int(new_range[1:].split(b",")[0])
        elif not in_header and raw.startswith(b"+") and path is not None:
            if any(byte > 127 for byte in raw):
                found.append((path, line_no))
            line_no += 1
    return found


def check_ascii() -> list:
    """New text must be plain ASCII. This catches letters such as i without a dot."""
    found = non_ascii_lines(git("diff", "-U0", "--no-color", REFERENCE_TAG))

    # Files that git does not track yet are new, so every line is checked.
    untracked = git("ls-files", "-z", "--others", "--exclude-standard")
    for name in untracked.decode().split("\0"):
        path = REPO / name
        if not name or not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue
        for line_no, line in enumerate(data.split(b"\n"), 1):
            if any(byte > 127 for byte in line):
                found.append((name, line_no))

    return [f"Non ASCII text in {name} line {number}" for name, number in found]


# Building


def compiler_version() -> str:
    """Return the first line of g++ --version, which names the exact compiler."""
    proc = subprocess.run(["g++", "--version"], capture_output=True, text=True)  # noqa: PLW1510
    if proc.returncode != 0:
        raise SetupError("g++ is not available")
    return proc.stdout.splitlines()[0]


def make(root: Path) -> None:
    """Build the tool inside the given directory."""
    jobs = str(os.cpu_count() or 1)
    proc = subprocess.run(  # noqa: PLW1510
        ["make", "-j", jobs], cwd=root, capture_output=True, text=True
    )

    if proc.returncode != 0 or not (root / "non-lin-search").is_file():
        tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-20:])
        raise SetupError(f"Build failed in {root}\n{tail}")


def build_reference(compiler: str) -> Path:
    """
    Build the unmodified sources from the reference tag.

    The result is cached and rebuilt only when the compiler changes.
    """
    root = SCRATCH_DIR / f"reference-{REFERENCE_COMMIT[:12]}"
    stamp = root / ".compiler"
    if (root / "non-lin-search").is_file() and stamp.is_file():  # noqa: SIM102
        if stamp.read_text() == compiler:
            return root

    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    archive = git("archive", REFERENCE_TAG)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(root, filter="data")
    make(root)
    stamp.write_text(compiler)
    return root


def build_candidate() -> Path:
    """
    Build a copy of the working tree.

    A copy keeps the build away from object files that may have made on
    the host with another compiler. Tracked files and new files that are not
    ignored are both copied, so uncommitted work is tested as well.
    """
    root = RUN_DIR / "candidate"
    root.mkdir(parents=True)
    listing = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for name in listing.decode().split("\0"):
        source = REPO / name
        if not name or not source.is_file():
            continue
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    make(root)
    return root


# Running


@dataclass(frozen=True)
class RunResult:
    """Everything a single run of the tool produced."""

    exit_code: int
    stdout: bytes
    stderr: bytes
    files: dict
    seconds: float


def run_tool(
    scenario: Scenario, root: Path, workdir: Path, with_new_flags: bool = False
) -> RunResult:
    """Run one scenario inside an empty directory and collect the results."""
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True)
    if scenario.outputs_folder:
        (workdir / "outputs").mkdir()

    started = time.monotonic()
    proc = subprocess.run(  # noqa: PLW1510
        scenario.command(root, with_new_flags),
        cwd=workdir,
        capture_output=True,
        timeout=RUN_TIMEOUT,
    )

    seconds = time.monotonic() - started

    files = {}
    for path in sorted(workdir.rglob("*")):
        if path.is_file():
            files[path.relative_to(workdir).as_posix()] = path.read_bytes()

    return RunResult(
        proc.returncode,
        proc.stdout,
        proc.stderr,
        files,
        seconds,
    )


# CNOT order

# A CNOT line of the original tool, with the target as the first argument.
OLD_CNOT = re.compile(
    rb"^(F\[([0-3])\] = CNOT1\()(F\[\2\]), (F\[[0-3]\])(\);)$", re.MULTILINE
)


def standard_cnot_order(result: RunResult) -> RunResult:
    """
    Rewrite the circuits of the reference with the target of a CNOT last.

    The original tool writes F[t] = CNOT1(F[t], F[c]) and the candidate
    writes F[t] = CNOT1(F[c], F[t]). Only the reference is rewritten, so a
    candidate that writes the old order fails. Every other byte stays as it
    is and is still compared.
    """
    files = {
        name: OLD_CNOT.sub(rb"\1\4, \3\5", data) for name, data in result.files.items()
    }
    return replace(result, files=files)


# Comparing


def first_difference(left: bytes, right: bytes) -> list:
    """Describe the first line where two outputs differ."""
    a = left.decode(errors="replace").splitlines()
    b = right.decode(errors="replace").splitlines()
    for number, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            return [
                f"\tFirst difference at line {number}",
                f"\t\tReference {x!r}",
                f"\t\tCandidate {y!r}",
            ]
    if len(a) != len(b):
        return [f"\tLine count differs. Reference {len(a)}, candidate {len(b)}"]
    # Same lines but different bytes, for example a missing final newline.
    return ["\tLines match but the bytes differ, for example in line endings"]


def compare(ref: RunResult, new: RunResult, with_stderr: bool = True) -> list:
    """Return a list of differences. An empty list means equal."""
    problems = []

    if ref.exit_code != new.exit_code:
        problems.append(
            f"Exit code differs. Reference {ref.exit_code}, candidate {new.exit_code}"
        )

    streams = [("Stdout", ref.stdout, new.stdout)]
    if with_stderr:
        streams.append(("Stderr", ref.stderr, new.stderr))
    for name, a, b in streams:
        if a != b:
            problems.append(f"{name} differs")
            problems.extend(first_difference(a, b))

    if sorted(ref.files) != sorted(new.files):
        problems.append("Set of output files differs")
        problems.append(f"\tReference {sorted(ref.files)}")
        problems.append(f"\tCandidate {sorted(new.files)}")

    for name in sorted(set(ref.files) & set(new.files)):
        if ref.files[name] != new.files[name]:
            problems.append(f"Content of {name} differs")
            problems.extend(first_difference(ref.files[name], new.files[name]))

    return problems


def first_circuit(ref: RunResult) -> RunResult:
    """
    The part of a reference run up to and including its first circuit.

    The tool prints a cost line right after it writes a circuit file. A run
    that stops there exits with code 0 and prints nothing to stderr.
    """
    lines = ref.stdout.splitlines(keepends=True)
    stdout = ref.stdout
    for number, line in enumerate(lines):
        if line.startswith(b"(cost :"):
            stdout = b"".join(lines[: number + 1])
            break
    files = {name: data for name, data in ref.files.items() if name.endswith("_0.c")}
    return RunResult(
        0,
        stdout,
        b"",
        files,
        ref.seconds,
    )


def compare_first_only(ref: RunResult, new: RunResult) -> list:
    """With --first-only the candidate must stop right after the first circuit."""
    return compare(first_circuit(ref), new)


HEADER_BEGIN = b"// --- METRICS BEGIN ---\n"
HEADER_END = b"// --- METRICS END ---\n\n"

# Node count at the first circuit with NCT_gc, keyed by the bit-sliced
# target. The node counts are the same on every machine.
FIRST_CIRCUIT = {
    "9B70 E16C 32E5 59A6": 3849110,  # PRESENT
    "A555 C03F 4787 29B3": 1846043,  # SKINNY
    "5563 3C59 4EB1 8778": 149629,  # GIFT
}

# LUT, parity, differential uniformity, linearity and algebraic degree of
# every target in the scenarios, keyed by the bit-sliced target. Linearity
# is the largest absolute Walsh value over all masks with a nonzero output
# mask.
SBOX_PROPERTIES = {
    "9B70 E16C 32E5 59A6": ("C56B90AD3EF84712", "even", "4", "8", "3"),  # PRESENT
    "A555 C03F 4787 29B3": ("C6901A2B385D4E7F", "even", "4", "8", "3"),  # SKINNY
    "5563 3C59 4EB1 8778": ("1A4C6F392DB7508E", "even", "6", "8", "3"),  # GIFT
    "5B70 E16C 32E5 99A6": ("5C6B90AD3EF84712", "odd", "6", "12", "3"),  # ODD
}
PROPERTY_KEYS = ("LUT", "Parity", "Diff. Uniformity", "Linearity", "Algebraic Degree")


def split_header(data: bytes) -> tuple:
    """Split a circuit file into its metrics fields and the original body."""
    if not data.startswith(HEADER_BEGIN) or HEADER_END not in data:
        return None, data
    head, body = data[len(HEADER_BEGIN) :].split(HEADER_END, 1)
    fields = {}
    for line in head.decode().splitlines():
        key, _, value = line.removeprefix("// ").partition(":")
        fields[key.strip()] = value.strip()
    return fields, body


def body_line(body: bytes, prefix: str) -> str | None:
    """Return the rest of the first body line that starts with prefix."""
    for line in body.decode().splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    return None


def check_run_fields(name: str, fields: dict) -> list:
    """
    Times, memory and the build differ between machines, so only their form
    is checked. Host is not checked at all.
    """
    problems = []
    try:
        times = float(fields["Wall time (s)"]), float(fields["CPU time (s)"])
        if min(times) < 0 or int(fields["Peak RSS (KiB)"]) <= 0:
            problems.append(f"{name} resource fields are out of range")
        time.strptime(fields["Date (UTC)"], "%Y-%m-%dT%H:%M:%SZ")
    except (KeyError, ValueError) as error:
        problems.append(f"{name} has a missing or malformed field {error}")
    if "--metrics" not in fields.get("Command line", ""):
        problems.append(f"{name} Command line does not show --metrics")
    if not fields.get("Command line", "").startswith("non-lin-search "):
        problems.append(f"{name} Command line keeps the folder of the program")
    if not fields.get("Build", "").startswith("commit "):
        problems.append(f"{name} Build is malformed")
    return problems


def check_properties(name: str, fields: dict) -> list:
    """The LUT and the S-Box properties must match the bit-sliced target."""
    known = SBOX_PROPERTIES.get(fields.get("Bit-sliced", ""))
    if known is None:
        return [f"{name} has a target without known properties"]
    return [
        f"{name} {key} is {fields.get(key)!r}, expected {value!r}"
        for key, value in zip(PROPERTY_KEYS, known)
        if fields.get(key) != value
    ]


def check_header(name: str, fields: dict | None, body: bytes) -> list:
    """
    The metrics header of one circuit file must agree with the file.

    The expected values come from the file name and from the lines that the
    original tool writes, so no scenario details are needed.
    """
    if fields is None:
        return [f"{name} has no metrics header"]

    bit_sliced = body_line(body, "//to : ")
    library = body_line(body, "// Logic Library : ")
    nodes = FIRST_CIRCUIT.get(bit_sliced or "")
    label = name.removeprefix("implementation").rsplit("_", 1)[0].strip("_")
    expected = {
        "Format version": "1",
        "Algorithm": label,
        "Bit-sliced": bit_sliced,
        "Library": library,
        "Result": "FOUND",
        "Reason": "-",
        "Threads": "1",
    }
    if nodes is not None and library == "NCT_gc" and name.endswith("_0.c"):
        expected["Nodes total"] = str(nodes)

    problems = [
        f"{name} {key} is {fields.get(key)!r}, expected {value!r}"
        for key, value in expected.items()
        if fields.get(key) != value
    ]

    cost = body_line(body, "// Cost : ")
    parts = fields.get("Meeting split", "").split()
    if len(parts) != 5 or parts[0] != "start" or parts[3] != "target":
        problems.append(f"{name} Meeting split is malformed")
    elif cost is None or int(parts[1]) + int(parts[4]) != round(float(cost) * 100):
        problems.append(f"{name} Meeting split does not match the cost line")

    return problems + check_properties(name, fields) + check_run_fields(name, fields)


def check_na_record(
    name: str, fields: dict | None, body: bytes, reason: str, nodes: str | None
) -> list:
    """An N/A record has the same fields as a header but no circuit."""
    if fields is None:
        return [f"{name} has no metrics header"]

    label = name.removeprefix("implementation").removesuffix("NA.c").strip("_")
    expected = {
        "Format version": "1",
        "Algorithm": label,
        "Result": "N/A",
        "Reason": reason,
        "Meeting split": "-",
        "Threads": "1",
    }
    if nodes is not None:
        expected["Nodes total"] = nodes

    problems = [
        f"{name} {key} is {fields.get(key)!r}, expected {value!r}"
        for key, value in expected.items()
        if fields.get(key) != value
    ]
    if body:
        problems.append(f"{name} has lines after the record")
    return problems + check_properties(name, fields) + check_run_fields(name, fields)


def strip_headers(new: RunResult) -> tuple:
    """Check and remove the metrics header of every circuit file."""
    problems = []
    files = {}
    for name, data in new.files.items():
        fields, body = split_header(data)
        problems += check_header(name, fields, body)
        files[name] = body
    stripped = RunResult(
        new.exit_code,
        new.stdout,
        new.stderr,
        files,
        new.seconds,
    )
    return stripped, problems


def compare_metrics(ref: RunResult, new: RunResult) -> list:
    """With --metrics only the header is new. The rest must stay the same."""
    stripped, problems = strip_headers(new)
    return problems + compare(ref, stripped)


def compare_first_only_metrics(ref: RunResult, new: RunResult) -> list:
    """Both flags together. The header is new and the run stops early."""
    stripped, problems = strip_headers(new)
    return problems + compare_first_only(ref, stripped)


def move_out_of_outputs(new: RunResult) -> tuple:
    """Every file must be inside the outputs folder. Move it to the top."""
    problems = []
    files = {}
    for name, data in new.files.items():
        folder, _, base = name.rpartition("/")
        if folder != "outputs":
            problems.append(f"{name} is not inside outputs")
        files[base] = data
    moved = RunResult(
        new.exit_code,
        new.stdout,
        new.stderr,
        files,
        new.seconds,
    )
    return moved, problems


def compare_outputs_folder(ref: RunResult, new: RunResult) -> list:
    """With an outputs folder the circuit files only move into it."""
    moved, problems = move_out_of_outputs(new)
    return problems + compare(ref, moved)


def compare_outputs_folder_first_only_metrics(ref: RunResult, new: RunResult) -> list:
    """An outputs folder together with --first-only and --metrics."""
    moved, problems = move_out_of_outputs(new)
    return problems + compare_first_only_metrics(ref, moved)


def compare_na(
    ref: RunResult, new: RunResult, code: int, reason: str, nodes: str | None = None
) -> list:
    """
    A search without a circuit leaves one N/A record and a new exit code.
    Everything else must stay as in the reference.
    """
    problems = []
    if new.exit_code != code:
        problems.append(f"Exit code is {new.exit_code}, expected {code}")
    records = [name for name in new.files if name.endswith("NA.c")]
    if len(records) != 1:
        problems.append(f"Expected one N/A record, found {sorted(new.files)}")
    for name in records:
        fields, body = split_header(new.files[name])
        problems += check_na_record(name, fields, body, reason, nodes)
    rest = RunResult(
        ref.exit_code,
        new.stdout,
        new.stderr,
        {name: data for name, data in new.files.items() if name not in records},
        new.seconds,
    )
    return problems + compare(ref, rest)


def compare_na_node_limit(ref: RunResult, new: RunResult) -> list:
    """With -r 1 the search stops after 100000000 / 12 nodes."""
    return compare_na(ref, new, 12, "node limit", "8333333")


def compare_na_cost_limit(ref: RunResult, new: RunResult) -> list:
    """With -l the search stops at the cost limit."""
    return compare_na(ref, new, 13, "cost limit")


# Mode B rules by name. Mode A uses "same", the plain comparison.
CHECKS = {
    "same": compare,
    "first_only": compare_first_only,
    "metrics": compare_metrics,
    "first_only_metrics": compare_first_only_metrics,
    "outputs_folder": compare_outputs_folder,
    "outputs_folder_first_only_metrics": compare_outputs_folder_first_only_metrics,
    "na_node_limit": compare_na_node_limit,
    "na_cost_limit": compare_na_cost_limit,
}


def check_expectation(scenario: Scenario, ref: RunResult) -> list:
    """
    The reference must behave as the scenario expects.

    Without this check two empty runs would pass and test nothing.
    """
    problems = []
    if ref.exit_code != scenario.exit_code:
        problems.append(
            f"Reference exit code is {ref.exit_code}, expected {scenario.exit_code}"
        )
    if len(ref.files) != scenario.files:
        problems.append(
            f"Reference wrote {len(ref.files)} files, expected{scenario.files}"
        )
    return problems


# Golden Outputs


def write_golden(scenario: Scenario, ref: RunResult) -> None:
    """Store a reference output, in the standard CNOT order, as golden output."""
    folder = GOLDEN_DIR / scenario.name
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "files").mkdir(parents=True)
    (folder / "exit_code").write_text(f"{ref.exit_code}\n")
    (folder / "stdout").write_bytes(ref.stdout)
    for name, data in ref.files.items():
        target = folder / "files" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def read_golden(scenario: Scenario) -> RunResult | None:
    """Load the golden output of a scenario, or None if there is none."""
    folder = GOLDEN_DIR / scenario.name
    if not folder.is_dir():
        return None
    files = {}
    for path in sorted((folder / "files").rglob("*")):
        if path.is_file():
            files[path.relative_to(folder / "files").as_posix()] = path.read_bytes()
    exit_code = int((folder / "exit_code").read_text())
    stdout = (folder / "stdout").read_bytes()
    return RunResult(
        exit_code,
        stdout,
        b"",
        files,
        0.0,
    )


# Main flow


def run_guards() -> int:
    """Run every guard and return the number of failed guards."""
    failures = 0
    guards = (
        ("reference tag", check_reference_tag),
        ("protected files", check_protected_files),
        ("ascii text", check_ascii),
    )
    for name, guard in guards:
        problems = guard()
        if problems:
            failed(f"guard {name}")
            for line in problems:
                problem(line)
            failures += 1
        else:
            passed(f"guard {name}")
    return failures


def check_determinism(scenario: Scenario, reference: Path) -> int:
    """Run the reference twice. Both runs must agree."""
    first = run_tool(scenario, reference, RUN_DIR / "determinism" / "first")
    second = run_tool(scenario, reference, RUN_DIR / "determinism" / "second")
    problems = compare(first, second)
    if problems:
        failed(f"determinism of the reference on {scenario.name}")
        for line in problems:
            problem(line)
        return 1
    passed(f"determinism of the reference on {scenario.name}")
    return 0


def run_pair(scenario: Scenario, reference: Path, candidate: Path) -> tuple:
    """Run one scenario on both binaries."""
    base = RUN_DIR / "scenarios" / scenario.name
    try:
        ref = run_tool(scenario, reference, base / "reference")
        new = run_tool(scenario, candidate, base / "candidate", with_new_flags=True)
    except subprocess.TimeoutExpired:
        return None, None
    return standard_cnot_order(ref), new


def report(scenario: Scenario, ref: RunResult | None, new: RunResult | None) -> int:
    """Print the outcome of one scenario and return 1 if it failed."""
    if ref is None:
        failed(f"{scenario.name} timed out after {RUN_TIMEOUT} s")
        return 1

    assert new is not None

    problems = check_expectation(scenario, ref)
    problems += CHECKS[scenario.check](ref, new)

    golden = read_golden(scenario) if scenario.golden else None
    if golden is not None:
        problems += [
            f"Golden {line}" for line in compare(golden, new, with_stderr=False)
        ]
    elif scenario.golden and GOLDEN_DIR.is_dir():
        # Once golden outputs exist in the repository, none may go missing.
        problems.append("Golden output is missing")

    if problems:
        failed(scenario.name)
    else:
        passed(scenario.name)
    print(detail("reference time", f"{ref.seconds:.1f} s"))
    print(detail("candidate time", f"{new.seconds:.1f} s"))
    print(detail("output files", len(new.files)))
    if scenario.golden:
        print(detail("golden output", "compared" if golden else "missing"))
    for line in problems:
        problem(line)
    return 1 if problems else 0


def select(args: argparse.Namespace) -> list:
    """Pick the scenarios that match the command line options."""
    chosen = [s for s in SCENARIOS if s.quick or not args.quick]
    if args.only:
        chosen = [s for s in chosen if args.only in s.name]
    return chosen


def parse_args() -> argparse.Namespace:
    """Read the command line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument(
        "--quick",
        action="store_true",
        help="run only the quick subset of scenarios",
    )
    parser.add_argument(
        "--only",
        metavar="N",
        help="run only scenarios whose name contains TEXT",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        metavar="N",
        default=min(4, os.cpu_count() or 1),
        help="run N scenarios at the same time",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep the scratch directory after a passing run",
    )
    parser.add_argument(
        "--update-golden",
        action="store_true",
        help="write holden outputs from the reference binary",
    )
    return parser.parse_args()


def main() -> int:
    """Run the whole suite and return the exit code of the script."""
    args = parse_args()
    started = time.monotonic()
    try:
        compiler = compiler_version()
        info("Build environment")
        print(detail("compiler", compiler))
        print(detail("reference", f"{REFERENCE_TAG} {REFERENCE_COMMIT[:12]}"))

        failures = run_guards()
        if check_reference_tag():
            # A wrong tag means a wrong reference. Nothing after this point
            # could be trusted, golden outputs least of all.
            raise SetupError(
                f"Tag {REFERENCE_TAG} does not point to the original upload"
            )

        reference = build_reference(compiler)
        print(detail("reference build", reference))

        if args.update_golden:
            for scenario in SCENARIOS:
                if scenario.golden:
                    ref = run_tool(
                        scenario, reference, RUN_DIR / "golden" / scenario.name
                    )
                    write_golden(scenario, standard_cnot_order(ref))
                    info(f"Golden output written for {scenario.name}")
            shutil.rmtree(RUN_DIR, ignore_errors=True)
            return 1 if failures else 0

        candidate = build_candidate()
        print(detail("candidate build", candidate))
    except SetupError as error:
        print(f"{tag('ERROR', BOLD, RED)} {error}", file=sys.stderr)
        return 2

    chosen = select(args)
    if not chosen:
        print(
            f"{tag('ERROR', BOLD, RED)} No scenario matches the selection",
            file=sys.stderr,
        )
        return 2

    failures += check_determinism(chosen[0], reference)
    info(f"Running {len(chosen)} scenarios with {args.jobs} parallel jobs")

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(lambda s: run_pair(s, reference, candidate), chosen))
    for scenario, (ref, new) in zip(chosen, results):
        failures += report(scenario, ref, new)

    elapsed = time.monotonic() - started
    total = len(chosen)
    if failures:
        failed(paint(f"{failures} checks failed", BOLD, RED))
        print(detail("scenarios run", total))
        print(detail("elapsed", f"{elapsed:.0f} s"))
        print(detail("scratch directory", RUN_DIR))
        return 1

    passed(paint(f"All {total} scenarios passed", BOLD, GREEN))
    print(detail("elapsed", f"{elapsed:.0f} s"))
    if not args.keep:
        shutil.rmtree(RUN_DIR, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
