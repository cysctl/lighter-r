# LIGHTER-R Framework (modified)

[![CI](https://github.com/cysctl/lighter-r/actions/workflows/ci.yml/badge.svg)](https://github.com/cysctl/lighter-r/actions/workflows/ci.yml)
[![LIGHTER-R Framework](https://img.shields.io/badge/Source_Repository-vdasu%2Flighter--r-blue?logo=github)](https://github.com/vdasu/lighter-r)


> LIGHTER-R is a tool to (near-)optimally implement a given 4x4 SBox using logic gates from a reversible logic library (with an associated cost metric).
>
> *Cited from: https://github.com/vdasu/lighter-r*

This repository is based on the original [LIGHTER-R](https://github.com/vdasu/lighter-r) code. It was made only to collect more metrics about the circuits that LIGHTER-R finds. The search algorithm is not changed, and a regression suite checks this.

## What Is New
- `--first-only` stops the search after the first circuit file is written.
- `--metrics` writes a metrics block at the top of each circuit file. The block gives the properties of the S-Box, the effort of the search and the environment of the run.
- With `--metrics`, a run that finds no circuit writes an N/A record and exits with code 12 or 13.
- The circuit files are written into the `outputs` folder when it exists.

Without the new options, the tool gives the same output as the original LIGHTER-R. Only the folder of the circuit files can differ.

## Installation
You need `git`, `make` and `g++` with OpenMP and C++17 support. Python 3 is only needed for the tests and for revsbox.

The installation steps are similar to the original steps.
```bash
git clone https://github.com/cysctl/lighter-r.git
cd lighter-r/
make
```
When the installation is completed successfully, the file `non-lin-search` is created in the `lighter-r` folder.

## Usage
The `non-lin-search` tool has the parameters below.

|Parameter|Description|Does it take an argument?|Argument Type|Example|
|---|---|---|---|---|
|`-o`|To define the arrival function (target S-Box).|Yes.|The LUT as 16 hex digits, or the bit-sliced form as 4 groups of 4 hex digits split by spaces.|`-o C56B90AD3EF84712` or `-o "9B70 E16C 32E5 59A6"`|
|`-i`|To define the start function. The default is the identity.|Yes.|Same as `-o`.|`-i "00FF 0F0F 3333 5555"`|
|`-s`|To label the name of the output file.|Yes.|A single word or a sequence of words joined by "_"|`-s PRESENT`|
|`-f`|To choose the gate library file.|Yes.|Path of a `.conf` file.|`-f libraries/NCT_gc.conf`|
|`-q`|To enable all reversible gates.|No.|-|`-q`|
|`-l`|To set the cost limit of the search.|Yes.|A whole number.|`-l 20`|
|`-r`|To set the memory limit of the search; the tool converts it to an internal node limit.|Yes.|A whole number.|`-r 1`|
|`-p`|To set the number of threads. Use `-p 1` to get the same result in every run.|Yes.|A whole number.|`-p 1`|
|`-u`|To expand only the start function.|No.|-|`-u`|
|`-v`|To print more information during the search.|No.|-|`-v`|
|`-w`|To write the search graphs into files.|No.|-|`-w`|
|`--first-only`|New. To stop the search after the first circuit file is written.|No.|-|`--first-only`|
|`--metrics`|New. To write a metrics block at the top of each circuit file. If no circuit is found, it writes an N/A record and exits with code 12 (node limit) or 13 (cost limit).|No.|-|`--metrics`|

## Example Usages
All examples use the PRESENT S-Box and the NCT gate library, and they are run from the `lighter-r` folder. They use `-p 1`, so every run gives the same circuit.

The repository has an `outputs` folder. When the tool runs from the `lighter-r` folder, the circuit files are written there. If the current folder has no writable `outputs` folder, the files are written to the current folder.

### 1. Basic run
```bash
./non-lin-search -q -o C56B90AD3EF84712 -s PRESENT -f libraries/NCT_gc.conf -p 1
```
The tool writes `outputs/implementation_PRESENT_0.c`. Each line between the input lines and the output lines is one gate. The last lines give the cost of the circuit and the library.
```c
// from : 00FF 0F0F 3333 5555 

F[0] = X[1];
F[1] = X[0];
F[2] = X[2];
F[3] = X[3];

F[2] = CNOT1(F[2], F[0]);
F[1] = CCNOT2(F[2], F[0], F[1]);
F[0] = CCNOT2(F[2], F[1], F[0]);
F[2] = CCNOT2(F[3], F[0], F[2]);
F[2] = CNOT1(F[2], F[1]);
F[3] = RNOT1(F[3]);
F[1] = RNOT1(F[1]);
F[0] = CNOT1(F[0], F[2]);
F[2] = CNOT1(F[2], F[3]);
F[3] = CNOT1(F[3], F[1]);
F[1] = CCNOT2(F[2], F[0], F[1]);

X[0] = F[2];
X[1] = F[1];
X[2] = F[0];
X[3] = F[3];

//to : 9B70 E16C 32E5 59A6 
// Cost : 11
// Logic Library : NCT_gc
```
The search goes on until no cheaper circuit can exist, so it can take a long time. If it finds a cheaper circuit later, it writes it as a new file with the next number.

The same S-Box can also be given in bit-sliced form. `-o "9B70 E16C 32E5 59A6"` gives the same circuit.

### 2. Stop at the first circuit
```bash
./non-lin-search -q -o C56B90AD3EF84712 -s PRESENT -f libraries/NCT_gc.conf -p 1 --first-only
```
The search stops as soon as the first circuit file is written. For PRESENT the basic run also writes only this one circuit, so the result is the same but the run is much shorter.

### 3. Add the metrics block
```bash
./non-lin-search -q -o C56B90AD3EF84712 -s PRESENT -f libraries/NCT_gc.conf -p 1 --first-only --metrics
```
The circuit file now starts with a metrics block. The times and the memory depend on the machine. The last lines of the block give the build, the host and the date, and they are left out here.
```c
// --- METRICS BEGIN ---
// Format version   : 1
// Algorithm        : PRESENT
// LUT              : C56B90AD3EF84712
// Bit-sliced       : 9B70 E16C 32E5 59A6
// Parity           : even
// Diff. Uniformity : 4
// Linearity        : 8
// Algebraic Degree : 3
// Affine Class     : CB12354769A08DEF
// Library          : NCT_gc
// Result           : FOUND
// Reason           : -
// Meeting split    : start 600 + target 500
// Nodes total      : 3849110
// Wall time (s)    : 5.961
// CPU time (s)     : 5.904
// Peak RSS (KiB)   : 393244
// Threads          : 1
// Command line     : non-lin-search -q -o C56B90AD3EF84712 -s PRESENT -f libraries/NCT_gc.conf -p 1 --first-only --metrics
// ...
// --- METRICS END ---
```

### 4. When no circuit is found
With `--metrics`, a run that finds no circuit writes an N/A record instead of a circuit and exits with code 12 or 13.

A cost limit that is too low gives code 13. PRESENT needs 11 gates, so there is no circuit within a cost of 8.
```bash
./non-lin-search -q -o C56B90AD3EF84712 -s PRESENT -f libraries/NCT_gc.conf -p 1 -l 8 --metrics
echo $?    # 13
```
The record is `outputs/implementation_PRESENT_NA.c`.
```c
// Result           : N/A
// Reason           : cost limit
```

The node limit gives code 12. Swapping the first two values of PRESENT gives `5C6B90AD3EF84712`, which is an odd permutation. NOT, CNOT and Toffoli gates on 4 wires only build even permutations, so this S-Box has no circuit with the NCT library. Without `-r`, the search runs until the memory runs out and leaves no record.
```bash
./non-lin-search -q -o 5C6B90AD3EF84712 -s ODD -f libraries/NCT_gc.conf -r 1 -p 1 --metrics
echo $?    # 12
```
The record is `outputs/implementation_ODD_NA.c`.
```c
// Parity           : odd
// Result           : N/A
// Reason           : node limit
```

## Metrics Block
With `--metrics`, every circuit file and every N/A record starts with a metrics block. Each line has a name and a value.

|Field|Meaning|
|---|---|
|Format version|The version of the block layout.|
|Algorithm|The label from `-s` or `-o`.|
|LUT|The target S-Box as 16 hex digits.|
|Bit-sliced|The target in bit-sliced form.|
|Parity|`even` or `odd`. An odd S-Box can never be built from NOT, CNOT and Toffoli gates on 4 wires.|
|Diff. Uniformity|The largest entry of the difference distribution table outside the row of the zero input difference.|
|Linearity|The largest absolute Walsh value over all masks with a nonzero output mask. This is twice the largest absolute entry of the linear approximation table.|
|Algebraic Degree|The largest degree of the four coordinate functions.|
|Affine Class|The representative S-Box of the affine equivalence class of the target. Every 4-bit permutation is in one of 302 classes.|
|Library|The name of the gate library.|
|Result|`FOUND` for a circuit and `N/A` when no circuit was found.|
|Reason|`-` for a circuit. `node limit` or `cost limit` for an N/A record.|
|Meeting split|The costs of the two halves of the circuit, from the start side and from the target side. The values are 100 times the library costs, so `start 600 + target 500` is a circuit of cost 11.|
|Nodes total|The number of nodes in the search graphs when the block was written.|
|Wall time (s)|The time from the start of the program until the block was written.|
|CPU time (s)|The CPU time of the program until the block was written.|
|Peak RSS (KiB)|The peak memory of the program.|
|Threads|The value of `-p`.|
|Command line|The command that was run.|
|Build|The Git commit of the code and the g++ version.|
|Host|The machine, the CPU, the operating system, the kernel and the C library.|
|Date (UTC)|The date and time when the block was written.|

The time to find the affine class is not counted in the wall time and the CPU time.

## Exit Codes
|Code|Meaning|
|---|---|
|0|The run ended normally. With `--metrics` it means that a circuit was found.|
|12|No circuit was found within the node limit of `-r`. Only with `--metrics`.|
|13|No circuit was found within the cost limit of `-l`. Only with `--metrics`.|

## Gate Libraries
The `libraries` folder has the gate libraries. In the file names, `gc` means gate count, `qc` means quantum cost and `2qbc` means two-qubit cost.

|File|Gates|Costs|
|---|---|---|
|`NCT_gc.conf`|`RNOT1`, `CNOT1`, `CCNOT2`|1, 1, 1|
|`NCT_qc.conf`|`RNOT1`, `CNOT1`, `CCNOT2`|1, 1, 5|
|`NCT_2qbc.conf`|`RNOT1`, `CNOT1`, `CCNOT2`|0.01, 1, 5|
|`MCT_gc.conf`|`RNOT1`, `CNOT1`, `CCNOT2`, `CCCNOT2`|1, 1, 1, 1|
|`MCT_qc.conf`|`RNOT1`, `CNOT1`, `CCNOT2`, `CCCNOT2`|1, 1, 5, 13|
|`MCT_2qbc.conf`|`RNOT1`, `CNOT1`, `CCNOT2`, `CCCNOT2` and four Fredkin gates|0.01, 1, 5, 5, 5, 5, 5, 5|
|`CPU.conf`, `TSMC65nm.conf`, `UMC180nm.conf`|Classical gates, not for reversible circuits|See the file|

## Converting Circuits With revsbox
[revsbox](https://github.com/cysctl/revsbox) is a separate Python library. It turns the circuit files of this tool into Qiskit circuits and saves them as OpenQASM 3 or PNG files. revsbox is not stable yet, so it can change over time.

```bash
git clone https://github.com/cysctl/revsbox.git
cd revsbox
pip install ".[draw]"
```

The example below reads the circuit file from the examples above.
```python
from revsbox.decomposition import to_nct
from revsbox.export import write_png, write_qasm
from revsbox.gate import SBoxGate
from revsbox.parser import load

ir = load("outputs/implementation_PRESENT_0.c")
gate = SBoxGate(ir, label="PRESENT")
circuit = to_nct(gate)

write_qasm(circuit, "PRESENT.qasm", layout=ir)
write_png(circuit, "PRESENT.png")
```
`gate` is a Qiskit gate and `circuit` is a Qiskit `QuantumCircuit`. LIGHTER-R moves the bits between the wires, so the comments at the top of the OpenQASM file show which qubit holds each bit. See the revsbox README for more.

## Testing
A regression suite makes sure that the changes do not alter the search algorithm. It builds the original code and the current code, runs both with the original options and checks that their outputs are the same byte for byte. It also checks the new options.

```bash
python3 -m unittest discover -s tests
python3 tools/regression.py --quick
python3 tools/regression.py
```
GitHub Actions runs the tests for every push and pull request to `develop` and `master`.

## AI Usage Policy
Commits that end with an `Assisted-by` line were made with an AI assistant. Commits without this line were made by the developer alone. This README, the pull request texts and the release notes were written by an AI assistant.

## License
This repository keeps the license of the original LIGHTER-R repository. The [LICENSE](LICENSE) file is the Eclipse Public License 2.0, the same file as in the original repository. Some source files from the original code also have headers that name the GNU General Public License version 3 or later. These headers are kept as they are.
