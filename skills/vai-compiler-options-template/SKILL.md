---
name: vai-compiler-options-template
description: Shared flag-catalog, compile-probe, measurement and ledger helpers for
  the compiler-options entry skills; not invoked directly. Use when a compiler-options
  entry skill needs shared flag selection, compile probes, measurements, or a run
  ledger.
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Compiler-Options Template

## Description

The product-independent part of the compiler-options skills. A product entry
skill runs the interview, writes the run's
inputs and runs the loop through this skill's CLIs, as the sections after the
product profile describe. Every script is in this skill's `scripts/`
directory:

- `flag_catalog.py` -- the catalog of legal non-default flags and its relevance
  policy;
- `compile_probe.py` -- one compile, fast (`--mode capability`) or complete
  (`--mode compile`), with a usable failure report;
- `offload_gap.py`, `model_ops.py`, `spill_check.py` -- compile and model
  evidence for flag proposals;
- `gap_report.py` -- `<run_dir>/gap_report.json`, in one schema for every
  product, on the best compiled iteration: the op types still on the CPU, by
  name (`residual_cpu_ops`), the compiler's messages and routes for each
  (`offload_gap.entries[].messages`), the spills, FM-driven or `other`, and
  the model's custom ops. Spill status `reason-column-missing` means the
  FM-driven state is unknown; the spilling layers are then listed under
  `unclassified`. Without a compiled iteration, `partial` names the latest
  compile that failed with partitions on the CPU, its numbers and each
  failed partition's nodes;
- `ai_analyzer_timing.py`, `normalize_timer_json.py` -- board timing through
  the AI Analyzer SDK;
- `ledger.py` -- the record of every iteration and the stop decision;
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/ledger.py" record --ledger <run_dir>/optimization_ledger.json --record <record>.json --product-profile <entry skill>/scripts/<product>_profile.py`
  appends one record and never rewrites the records before it;
- `final_report.py` -- the run's final report, `<run_dir>/final_report.md`,
  from its summary, ledger and settings (see *Outputs*);
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/final_report.py" --run-dir <run_dir> --product-profile <entry skill>/scripts/<product>_profile.py [--notes <notes>.md]`;
- `metrics.py` -- the metric registry the ledger ranks through;
- `config_flags.py` -- a config's flags under their canonical names (a
  frontend flag is `<first frontend key>:<name>`), read from the
  `CONFIG_LAYOUT` section and written back without rewriting inherited tokens;
- `protected_flags.py` -- the protected-flags file format and the check (see
  *Inputs*); standard library only, so other skills import it;
- `run_settings.py` -- `run_settings.json`, every interview answer of a run, so
  that the run never asks (see *Inputs*).
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_settings.py" check <work_dir>/run_settings.json --product-profile <entry skill>/scripts/<product>_profile.py [--protected-flags <file>]`
  prints the resolved settings, or every problem with exit code 3.
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_settings.py" new --work-dir <work_dir> --answers '<json>' --product-profile <entry skill>/scripts/<product>_profile.py [--protected-flags <file>] [--replace <settings>]`
  writes the interview answers as the settings file in the work dir and
  checks it the same way (see *Run settings*). A run
  writes to the work dir itself while that holds no run, else to the next
  `<work_dir>/run-NNN/` from `run-002`; its `run_identity.json` pins the
  product (the profile's `NAME`), model, device, objectives and the protected,
  fixed and user-set flags, and a run with the same identity resumes there;
- `loop_inputs.py` -- what `select_flags.py` starts each iteration from, read
  and checked: the run settings, profile, catalog, findings and starting
  config, the config of iteration 0, the user-set flags, and the run's
  directory and ledger;
- `select_flags.py` -- the flags of a run's next iteration: iteration 0 is
  the unchanged baseline (the starting config, the user-set flags it lacks at
  the user's values, then the profile's `ANALYSIS_SETTINGS`, `findings.json`'s
  `required` flags and the protected values, each of these three replacing
  what comes before it), and
  every later iteration changes up to three flags of the best config so far,
  ranked seed, CPU-resident op, model op, lever, then generic keyword; once a
  run unlocks its user-set flags, their alternative values come first.
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/select_flags.py" --run-settings <work_dir>/run_settings.json --product-profile <entry skill>/scripts/<product>_profile.py [--config <config>] [--user-config <config> | --no-user-config] [--findings <findings>.json] [--protected-flags <file>]`
  writes `<run_dir>/iteration_<i>/proposal.json` and prints its path and the
  `run_dir`; a new run also keeps a copy of its settings file as
  `<run_dir>/run_settings.json`. It exits 4 when nothing is left to propose,
  and 3 for an input it cannot use. `--report-only` prints every candidate
  value. A flag with a candidate value is not listed in `fixed_flags`, and
  a fixed flag is not listed in `excluded`. A candidate that needs consent
  also appears in `excluded` with the reason consent is needed. The report
  lists the flags in no other bucket as `not_considered` (each with why), the
  candidates grouped by the model op they name as `clusters` (per op
  keyword, its op types with their node counts, the flags, and as `also_in`
  each of those flags that sits in other clusters too, with their
  keywords), and the user-set flags of `--user-config` (by default
  `--config`; none with `--no-user-config`) as `user_flags`. It writes that
  JSON to `<run_dir>/selection_report.json` and does not claim the run. A flag
  the run's exclusion list names is `not considered: <flag> because explicitly
  excluded in config` in each `iteration_<i>/report.txt`; that line records
  the exclusion and is not a selection reason;
- `run_iteration.py` -- one iteration of a run: it compiles the proposal
  `select_flags.py` wrote, or with `--confirm-best` the best capability
  probe's config at full depth, with `compile_probe.py` in
  `<run_dir>/iteration_<i>/`, and kills a compile after 8 h; for a board-timed
  objective (`e2e_latency`, `npu_latency`) it then runs the settings' board
  command, also for at most 8 h, and reads its timing. The board command runs in the iteration's directory;
  a relative program with a path separator, such as `./run_board.sh`,
  resolves against the settings file's directory, and a bare program name is
  looked up on PATH. It appends the record, decides whether the run stops
  (a run that stalls unlocks the user-set flags once instead), writes
  `iteration_<i>/report.txt` (one `not considered: <flag> because <reason>`
  line per catalog flag that no iteration changed), and rewrites
  `optimization_summary.json`, with what became of the user-set flags as
  `user_flags` and the path of the best compiled config as `best_config`,
  `best/<CONFIG_FILE>` (the best compiled config) and `gap_report.json`.
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_iteration.py" --run-settings <work_dir>/run_settings.json --product-profile <entry skill>/scripts/<product>_profile.py (--proposal <run_dir>/iteration_<i>/proposal.json | --confirm-best | --rewrite-outputs) [--compile-depth capability|full] [--config <config>] [--user-config <config> | --no-user-config] [--findings <findings>.json] [--protected-flags <file>]`
  prints the index, whether it compiled, the failure, `should_stop`, the stop
  reasons, the `result.json` path, the `run_dir` and the `report` the user
  sees after the iteration, which it also writes to
  `iteration_<i>/report.txt`, plus `"unlocks_user_flags": true` when it
  unlocked them, and exits 0; a proposal
  it refuses, and an input it cannot use, stop it with exit code 3 before
  anything is compiled. With the same inputs, `--status (--index <i> |
  --confirm-best)` prints `{"state": "done|running|not-started", "result":
  <result.json or null>}` and writes nothing;
- `compile_prompt.py` -- the prompt for the sub-agent that runs one
  `run_iteration.py` call, with the run's values (see *The loop*); it prints
  the prompt, writes nothing, and exits 3 for an input it cannot use;
- `iteration_commands.py` -- the commands `run_iteration.py` runs, each
  within its time limit: the compile, with `compile_probe.py`, and the
  board command, which it then times; a command past its limit, or one an
  interrupt stops, is killed with its process group (on Windows the
  `taskkill /T` tree), and on Linux it also dies with `run_iteration.py`; a
  process that leaves the group, such as a daemon or a docker container,
  survives;
- `run_notes.py` -- `<run_dir>/run_notes.md`, the notes the agent keeps so
  that a long run does not lose its rules or its decisions.
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_notes.py" init <run_dir> --rules-from <entry skill>/SKILL.md`
  writes them with a `## Rules` section, the entry skill's own `## Rules`
  section copied verbatim, and an empty `## Run log`; on notes that exist, as
  when a run resumes, it keeps the log and replaces only rules that differ.
  `python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_notes.py" add <run_dir> "<entry>" [--kind <kind>] [--iteration <i>] [--by user|agent]`
  appends one entry to the log and keeps every entry before it; an
  `exclusion` needs `--by`, who left the flag out. Both exit 3, writing
  nothing, for an input they cannot use;
- `product_profile.py` -- loads the calling entry skill's product profile.

## Product profile

Product data reaches the template only through a product profile: a plain
Python file `<product>_profile.py` in the entry skill's own `scripts/`
directory that imports nothing from this skill. It defines these module-level
names:

| Name | Holds |
|---|---|
| `NAME` | the product token |
| `CONFIG_DOC` | URL of the product's EP configuration documentation |
| `CONFIG_FIELDS` | one dict per compiler configuration field worth a compile, with exactly the keys `name`, `type`, `default`, `description` and `anchor` (the `CONFIG_DOC` section to cite; `""` cites the page) |
| `CONFIG_FILE` | the file name of the product's EP config; each iteration writes one, and a run keeps the best one as `best/<CONFIG_FILE>` |
| `EXCLUDED_FLAGS` | flag name to the cited reason it is never worth a compile (for example, it needs an input file the skill cannot produce); never proposed |
| `NEEDS_CONSENT_FLAGS` | flag name to the cited reason it needs the user's consent |
| `GOAL_CONFLICTS` | flag name to the objectives it works against |
| `SUMMARY_FILES` | the compiler's pass summaries, keys `preliminary` and `final` |
| `SUMMARY_PATTERNS` | one regular expression per summary line the template reads (keys in `product_profile.SUMMARY_PATTERN_KEYS`) |
| `PARTITION_PREFIX` | name prefix of a partition's cache directory and timeline row |
| `PARTITION_TIMER_PREFIX` | name prefix of the EP's per-partition timer files |
| `L2_BYTES_PER_COLUMN` | L2 bytes of one column, for the pre-compile spill estimate |
| `DEVICE_ALIASES` | device shorthand to the device ID it stands for; `ProductProfile.resolve_device(device)` returns the ID for a shorthand in any letter case, and any other device stripped but otherwise unchanged |
| `ALLOWED_HANDOFFS` | names of the hand-offs the user may approve for a run; empty when the product allows none |
| `TEMPLATE_HANDOFFS` | optional: names of the hand-offs this template itself offers (no orchestrator descriptor); `()` when absent |
| `BOARD_RUNNERS` | the board runners a run may use without the user supplying one, relative to the profile's directory |
| `BOARD_RUNNER_HINT` | the next step to give the user when the runner is missing or incompatible |
| `board_runner_options(device)` | any options the profile requires for an EP device ID, or `()` when runner options come from the caller |
| `CONFIG_LAYOUT` | where a config keeps its flags, with the keys `pass_plugin` (the `plugin` of the pass that holds them), `section` (that pass's key for the flag dict), `device_field` (the device key in the flag dict) and `frontend_keys` (the list of flag-dict keys that hold frontend flag tokens, canonical one first), and optionally `file_flags` (the list of frontend flag names whose value is a file path, which the loader rebases like a custom-op path; empty when absent) |
| `ANALYSIS_SETTINGS` | canonical flag name to the value every compiled config needs so that the compile leaves the evidence the template reads, for example `keep_outputs: True` |
| `LEVERS` | canonical flag name to a lever: a dict with the keys `objectives` (the objectives the flag serves), `values` (the values to try, in that order) and `reason` (why, citing the flag's documentation), and optionally `device_values` (device ID to the values to try on that device instead, for a flag whose range depends on the device) and `exhaust` (a bool: the no-improvement limit waits until every value is tried) and `exhaust_misses` (a positive int, only with `exhaust`: the limit waits no longer once that many iterations in a row that changed the flag did not become the new best) and `alone` (a bool: an iteration that changes the flag changes no other flag of its base); `objectives`, `values` and each list of `device_values` are non-empty lists, and the objectives and the reason non-empty strings. `ProductProfile.levers` holds each as `Lever(objectives, values, reason, device_values, exhaust, alone, exhaust_misses)`; `Lever.values_for(device)` gives the values for a run's device |
| `CATALOG_SCOPE` | which flags of the catalog page the product proposes from: `"public"`, the public ones only, or `"all"`, every flag, non-public ones included; a flag the page marks removed or unavailable is left out either way |
| `find_catalog()` | path of the product's flag catalog page, or `None` when it finds none; `load_catalog` then raises `FlagCatalogError`, so the template never runs without a catalog |
| `catalog_not_found_hint()` | what was searched and how to fix it, shown when no page is found |
| `capability_device(device)` | the device token a direct call of the compiler needs for an EP device ID; the fast probe compiles through the product's EP and no longer reads it |
| `CAPABILITY_SETTINGS` | optional: canonical flag name to the value the EP sets before it calls the compiler; the fast probe compiles through the EP and no longer reads it; `{}` when absent |
| `compile_model(model, config, cache_dir, keep_cache)` | runs one complete compile through the product's EP |
| `scan_compile_errors(cache_dir)` | errors the compile logged in its cache |
| `baseline_config(device)` | a new minimal config for an EP device ID, the starting config of a run that is given none |

The catalog page decides which flags exist. The profile only marks the ones
never worth a compile, the ones that need consent and the ones that work
against an objective; nothing in the catalog is dropped, so a held-back flag
can still be explained with its reason.

Callers load the profile once and pass it on:

- in Python, `profile = product_profile.load_profile("<entry skill>/scripts/<product>_profile.py")`
  and then `flag_catalog.load_catalog(profile=profile)`; `load_profile` raises
  `ProfileError` naming the file and any missing or malformed name;
- on the command line, `compile_probe.py --product-profile <path>` and
  `ai_analyzer_timing.py --product-profile <path>`.

## Inputs from the entry skill

The profile is the only product input. Besides it, an entry skill's snippets
use:

- `VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS` -- environment variable set to this
  skill's `scripts/` directory, which snippets put on `sys.path` or call
  scripts from; this skill is installed in the same `skills/` directory as the
  entry skill, and the entry skill says how to build the path;
- `<skill_dir>` -- placeholder for the entry skill's own directory, which holds
  its profile;
- the loaded profile, passed on as `load_catalog(profile=...)` in Python or
  `--product-profile <path>` on the command line.

## Inputs

Besides the product profile, a run reads the files below, which the entry
skill writes before its first call. A flag in them has its canonical name, as
`config_flags.py` reads it: a key of the profile's `CONFIG_LAYOUT` section as
it is, and a frontend flag as `<first frontend key>:<name>`. Its value has the
flag's catalog type: a JSON bool for a `bool` flag, a number for an `int`.

### Run settings

`run_settings.json`, schema version 2, holds every interview answer, so that
the run never asks:

| Key | Holds |
|---|---|
| `schema_version` | `2` |
| `model` | the ONNX model file |
| `device` | a device ID, or a shorthand of the profile's `DEVICE_ALIASES` |
| `objectives` | distinct metric names, in priority order: `compile`, `offload`, `npu_latency` (the NPU inference time), `e2e_latency` (the end-to-end inference time, host and NPU; the deprecated alias `latency` loads as `e2e_latency`, and a run started with it resumes) |
| `targets` | `{"offload": <0 to 100>}` when `offload` is one of the objectives, else `{}` |
| `stop` | `{"max_no_improvement": <int, at least 1>, "max_iterations": <int, at least 1, or null>}` |
| `mode` | `autonomous` or `hitl` |
| `compile_depth` | `capability` (the fast probe) or `full`; `full` for a model with a dynamic input |
| `board` | `null`, or `{"command": [<string>, ...], "timing_dir": <string>}`, optionally with `"user_runner": <bool>`; give it whenever a board is available, also for objectives the board does not measure, because it decides the default goal (see `objectives_request`) |
| `work_dir` | where the run writes; it need not exist |
| `auto_run_handoffs` | optional: the hand-offs the profile allows that may run unasked |
| `handoff_inputs` | optional: the interview answers of each allowed hand-off |
| `protected_flags` | optional: as in a protected-flags file |
| `spill_workdir` | optional: `null`, or an existing compile output dir to read spills from |
| `excluded_flags` | optional: `{<canonical flag>: <reason>}`, flags this run never proposes, on top of the profile's `EXCLUDED_FLAGS` |
| `objectives_request` | the user's own words that ask for `objectives` other than the default goal, `["offload", "npu_latency"]` (`["offload"]` with `board` `null`), with `compile` added anywhere or not; required for any other goal, and for `e2e_latency` they must ask for the end-to-end time (`ledger.resolve_optimization_goal`). A prompt hint such as "offload is in scope" is not a request. Settings a run already started from, with the objectives of that run's `run_identity.json`, load without it, so a run started before this key existed resumes; kept settings edited to another goal are checked |

A board-timed objective is one only a run on the board can measure:
`e2e_latency`, the end-to-end time (host pre/post-processing plus the NPU),
or `npu_latency`, the time of the NPU alone. The board is the whole device,
host CPU and NPU, not the NPU. A board-timed objective needs a `board` and
`compile_depth` `full`, and autonomous
mode needs the `handoff_inputs` of each auto-run hand-off. No key may
appear twice anywhere in the file. Relative paths resolve against the settings
file's directory. `run_settings.py check` reports every problem at once.

A model with a dynamic input, one whose graph input has a symbolic or unnamed
dimension (a dynamic batch), no declared shape or a type that is not a tensor
(`model_ops.has_dynamic_inputs`), needs `compile_depth` `full`. The fast probe
(`get_capability_v5`) rejects every op of such a model as having a "non-static
shape" and so estimates an offload far below the real one. A full compile goes
through the product's execution provider, which resolves a dynamic batch
dimension to 1; other dynamic dimensions have not been checked, and if the
provider cannot resolve one the run ends at iteration 0 as `compile-failed`.
`run_settings.py new` writes `full` for such a model. `run_iteration.py`
compiles it at full depth even when a settings file says `capability`, and
`run_settings.py check` prints a warning for that file; `run_iteration.py`
refuses `--compile-depth capability` for it, as it does for a board-timed
objective. A model that cannot be loaded is not called dynamic: the run's own
checks report it.

The board command runs after each full compile of a run with a board-timed
objective, as an
argument list without a shell, in the iteration's directory
`<run_dir>/iteration_<i>/`:

- Its strings may hold the placeholders `{iteration_dir}`, `{model}`,
  `{cache_dir}` (the compile's cache dir, `iteration_<i>/<model stem>/`) and
  `{config}` (the iteration's config file). Each is filled in with
  an absolute path; `{{` and `}}` write a literal brace.
- The program, the first string, is a bare name, which is looked up on PATH
  (`python3`), or a path; a relative path with a path separator
  (`./run_board.sh`) resolves against the settings file's directory. Every
  other argument stays as written, so give a script that the program runs by
  its absolute path.
- `timing_dir` is the directory where each iteration's board run leaves its
  timer files, so it names that iteration's own directory through a
  placeholder, `{iteration_dir}` or `{cache_dir}`. `run_settings.py check`
  refuses one without either, since a directory every iteration shares would
  still hold the previous iteration's timer files. A relative one resolves
  against the settings file's directory.
- Unless `user_runner` is `true`, which says the user supplied the runner,
  the command runs one of the profile's `BOARD_RUNNERS`, directly or through
  a Python interpreter, with the options `board_runner_options(device)` gives,
  and the check refuses any other command. Never set `user_runner` for a
  runner written for this run.

One settings file per run: write a new settings file for each run with
`run_settings.py new --work-dir <work_dir> --answers '<json>' --product-profile
<profile>`. The answers are an object with the keys of the table but
`schema_version` and `work_dir`, which it writes itself. It makes `model`,
`work_dir` and `spill_workdir` absolute, resolves the device through the
profile, keeps `targets` only with an `offload` objective, keeps `board` as
answered, sets `compile_depth` to `full` with a board-timed objective
or with a model that has a dynamic input (see below), and checks the result as
`check` does. It writes `<work_dir>/run_settings.json`
and prints `{"settings", "findings"}`: that file and the findings file that
goes with it (`findings.json`, or `findings-<n>.json` for a numbered settings
file). When `run_settings.json` exists and a run started from it, the next
run's file is `run_settings-<n>.json` with the lowest free `<n>` from 2.
When it exists and no run started from it, exit 3 says to fix it with
`--replace`: a second file makes the first `select_flags.py` call refuse to
start. Exit code 3 lists every problem and writes nothing. Fix a problem
with `--replace <settings>` until the run has started, that is until the
first `select_flags.py` call without `--report-only` writes
`run_identity.json`; `run_settings.py check` and `--report-only` start
nothing. Never overwrite a file a run started from, since that run may
resume from it: `--replace` refuses one. A new run keeps a copy of the file
it started from as `<run_dir>/run_settings.json`.

To leave a flag out once the run has started, never edit the settings: a
changed `excluded_flags` is another run, from iteration 0. Pass
`--exclude <flag>=<reason>` (repeatable) to `select_flags.py` instead. It
records the flag in `<run_dir>/excluded_flags.json`, and from that proposal
on no proposal changes it; every later call of either CLI reads the file,
each proposal lists it as `excluded_during_run`, and so does the summary,
which the call updates at once. An exclusion only stops new proposals: it
does not unset a value the base iteration already sets, which stays in
every later compile and in the best. It exits 3, writing nothing, for a run
that has not started (put the flag into `excluded_flags` then), a flag the
catalog lacks, a value without a reason, and together with `--report-only`. To take a flag back
into the run, remove its entry from `excluded_flags.json`; both CLIs exit 3
naming that file while it holds a flag the catalog lacks.

### Findings

`findings.json` holds what the entry skill knows about the model that the loop
cannot find itself: `{"schema_version": 1, "required": [<entry>, ...],
"candidates": [<entry>, ...]}`. An entry is exactly `{"flag", "value",
"source", "rationale"}`: the flag, its value, where the value comes from (a
page or file the user can open) and why, in one line. A flag appears once in
the whole file, and a required value is never `null`.

- A `required` flag is set from iteration 0 on and is fixed for the run; it
  replaces a different value of the starting config.
- A `candidates` entry is a seed, a value worth trying, ranked ahead of the
  loop's own evidence. A seed outside the catalog, held back by the relevance
  policy, of another type than its flag, for a fixed or protected flag, equal
  to the base's value or already tried is dropped, and
  `select_flags.py --report-only` lists it under `dropped_seeds`, with why. A
  seed for a user-set flag counts only once the run unlocks the user-set
  flags, as one of that flag's alternative values.

### Protected flags

A protected-flags file names the flags that another skill protects, as a JSON
object `{<flag>: {"value": <value, or null>, "source": <who protects it>}}`;
`null` means that the flag must stay unset. `--protected-flags` merges the
file with the settings' `protected_flags`, and a flag protected with two
values stops the run. A protected value is set in iteration 0 (a flag
protected as unset is removed there), replaces a different value of the
starting config and never changes; a protected value that contradicts a
required one stops the run. `protected_flags.py` imports only the standard
library, so other skills import the check:

```python
sys.path.insert(0, os.environ["VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS"])
from protected_flags import ProtectedFlag, load_protected_flags, merge_protected_flags, protected_violations
```

### The starting config and the user's config

`--config` names the config that iteration 0 starts from; without it,
iteration 0 starts from the profile's `baseline_config(device)`. The flags of
the user's own config, all but its device, are the user-set flags, by default
those of `--config`. When the starting config is not the user's own,
as in an orchestrator round whose config a hand-off wrote, `--user-config`
names the user's config, and `--no-user-config` says that there is none.

A relative path that a config gives a custom op, its `op_config` and the
pattern files of `custom_ops_patterns`, resolves against the folder of the
config file that names it. So does the path of a frontend flag that takes a
file, when the product profile lists the flag in the `file_flags` of its
`CONFIG_LAYOUT`. The template makes these paths absolute before it copies the
config into `iteration_<i>/`, because each probe runs from that folder. A file
of either kind that does not exist stops the run before any iteration is
written: `select_flags.py` and `run_iteration.py` exit 3 and name the file. The
path of a flag the profile does not list is not rebased and resolves against
the iteration folder, so the compile fails to find it: give such a path as an
absolute one.

## The loop

A run is a series of iterations in one run directory, each one call of
`select_flags.py` and one of `run_iteration.py`:

1. Check the settings with `run_settings.py check`.
2. Call `select_flags.py`. It writes the next iteration's proposal,
   `<run_dir>/iteration_<i>/proposal.json`, and prints `{"status", "index",
   "proposal", "changes", "run_dir"}`. Iteration 0 is the unchanged baseline
   (status `baseline`); every later one changes up to three flags
   (`proposed`). Exit code 4 ends the loop, and step 6 follows: with status
   `exhausted` nothing is left to propose; with status `stopped` the run had
   stopped already (after `--confirm-best`, or while the stop rules of the
   current settings still fire), and `stop_reasons` say why. Exit code 3
   means an input it cannot use; the error says which. Every output carries
   `resumed`: `true` when the run existed before the call, which holds on
   every call after a run's first. On the first call of a session it means a
   run that an earlier session started: the entry skill then tells the user,
   with the run's iterations so far, and asks whether to continue it.
3. In `hitl` mode, the entry skill shows the proposal and asks the user
   whether to run it; this skill never asks. A change the user declines
   moves from `changes` to `declined` in the proposal file; never delete it.
   The record keeps it and it counts as tried, so no later proposal offers
   it again. A proposal whose every change was declined compiles nothing:
   its record has the failure `declined` and counts toward the stop rules.
   When the user stops the loop instead, call nothing more; no stop rule
   fired, so `final_stop_check.reasons` is empty, `--confirm-best` exits 3,
   and the report says that the user stopped the run.
4. Call `run_iteration.py` with the proposal. It compiles, measures and
   records the iteration and decides whether the run stops. It prints
   `{"index", "compiled", "failure", "should_stop", "reasons", "result",
   "run_dir", "report"}` and exits 0, whether the compile succeeded or not.
   `report` is what the entry skill shows the user after every iteration:
   the flags it changed, each from the value of the iteration it changed,
   or for `--confirm-best` whether the full compile passed; the best
   iteration so far, none after a failed confirm; and the table of every
   iteration. Exit code 3
   means that it refused the proposal or an input before anything compiled,
   or that it could not record the iteration or write an output; the error
   says which. When only an output failed, the record is in the ledger:
   `run_iteration.py --rewrite-outputs`, with the same inputs, writes the
   summary, best config and gap report again and compiles nothing.
5. Repeat from step 2 until `should_stop` is true.
6. When the best iteration is a capability probe, call `run_iteration.py`
   once more, with `--confirm-best` instead of a proposal: it compiles that
   iteration's config at full depth. It follows a stop: the last record's,
   or `no-untried-flags` when a `select_flags.py --exclude` after that
   record left nothing to propose (`select_flags.py` exits 4 with status
   `exhausted`). When the last record did not stop the run and flags are
   left to propose, as after a user stops the loop early, it exits 3 before
   anything is written. That iteration usually ends the run: its record
   repeats the stop decision it confirms, with `should_stop` true, so the
   printed JSON and the summary's `final_stop_check` keep the run's reasons.
   When that full compile fails, the summary's status is `confirm-failed`,
   `best_config` is null and `best/` holds no config: the probe passed only
   the frontend check. Never return to step 2 after either. The exception:
   when the stop was `target-reached` and the full compile misses the target,
   the stop rules decide again without the probe's estimate. When they print
   `should_stop` false, the run goes on from the confirmed iteration: return
   to step 2. Every later iteration compiles at full depth, whatever the
   settings' `compile_depth` says, and `--compile-depth capability` is
   refused.
7. Report from the outputs in `run_dir` (see *Outputs*).

```bash
python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/select_flags.py" \
  --run-settings <settings> \
  --product-profile <entry skill>/scripts/<product>_profile.py \
  [--config <config>] [--user-config <config> | --no-user-config] \
  [--findings <findings>] [--protected-flags <file>] [--catalog-html <page>]
python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/run_iteration.py" \
  --run-settings <settings> \
  --product-profile <entry skill>/scripts/<product>_profile.py \
  --proposal <run_dir>/iteration_<i>/proposal.json \
  [--config <config>] [--user-config <config> | --no-user-config] \
  [--findings <findings>] [--protected-flags <file>] [--catalog-html <page>]
```

**Give every call of a run the same inputs.** `--run-settings`, `--product-profile`,
`--config`, `--user-config` or `--no-user-config`, `--findings`,
`--protected-flags` and `--catalog-html` are the same on every call, of both
CLIs. They decide the run's identity, its iteration 0 and its candidates: a
call with other inputs can belong to another run, in another directory, where
`run_iteration.py` refuses the proposal of this one.

**Never run `run_iteration.py` under a short timeout.** One call compiles for
up to 8 hours and, in a run with a board-timed objective, then runs the board
command for up to 8 hours more. Run it this way, in a sub-agent or in your own
session:

1. Run it as one foreground Bash call, with its output going to a file whose
   directory exists, and a timeout that covers those limits plus 10 minutes,
   so that `run_iteration.py` records its own timeout first. A proposal's
   file is `<run_dir>/iteration_<i>/run_iteration.out`, in the directory
   `select_flags.py` created. `--confirm-best` creates `iteration_<i>`
   itself, so its file is `<run_dir>/run_iteration_<i>.out`.
2. Never end the turn while it runs, and send no interim message: when a
   sub-agent's turn ends, its compile is killed and nothing is recorded.
   Only when the Bash tool's maximum timeout is shorter than that, start it
   in the background instead and wait in steps of at most 9 minutes, checking
   after each step whether the process still runs, until it has exited.
3. When it has exited, read its JSON from the output file, and its exit code.

Before running an iteration again, call `run_iteration.py --status` with the
same inputs and `--index <i>`, or `--confirm-best` for the confirm. It writes
nothing and prints `{"state", "result"}`: `running` while another call holds
`.iteration_<i>.lock`, so wait for it as above; `done` when `result.json` or
the ledger has the iteration, so read `result`, its `result.json` (`null`
when only the ledger has it); `not-started` otherwise. A second call while
the first still runs refuses with exit 3, naming the lock; that exit 3 never
ends the run.
To stop a call, send SIGINT (Ctrl-C), or on POSIX SIGTERM:
`run_iteration.py` then kills the compile or board command with its process
group, records nothing of the unfinished iteration, and exits 130 or 143. A
process that left the group, such as a daemon or a docker container,
survives. A SIGKILL cannot be handled and leaves the compile running, and so
does a SIGTERM on Windows.

A sub-agent gets only its prompt, not your shell. Get the prompt from
`compile_prompt.py`, with the call's inputs, `--proposal` or `--confirm-best`,
and `--env-setup <command>` when the entry skill sets up its product
environment first, and send it unchanged. It holds the run's values, not
placeholders, the procedure above with the run's timeout in milliseconds,
the `run_iteration.py` command and
the `run_iteration.py --status` command the sub-agent checks with:

```bash
python3 "$VAI_COMPILER_OPTIONS_TEMPLATE_SCRIPTS/compile_prompt.py" \
  --run-settings <settings> \
  --product-profile <entry skill>/scripts/<product>_profile.py \
  (--proposal <run_dir>/iteration_<i>/proposal.json | --confirm-best) \
  [--config <config>] [--user-config <config> | --no-user-config] \
  [--findings <findings>] [--protected-flags <file>] [--catalog-html <page>] \
  [--env-setup <command>]
```

When the sub-agent returns without the JSON, call `run_iteration.py --status`
for iteration `<i>` before anything else.

**The run directory.** Both CLIs print the `run_dir` they used, and every
output of the run lies there. The first run in a work dir writes into the work
dir itself. When the work dir holds a different run, a new run gets the next
`<work_dir>/run-NNN/`, from `run-002`, and stderr names it. A call whose run
identity matches a run in the work dir resumes that run, so a fresh start with
the same inputs needs another work dir.

**After an unlock.** A call that prints `"unlocks_user_flags": true` has
`should_stop` false although its `reasons` name a stall (see *Stop*). From the
next iteration on, the user-set flags are open for overwrite, and their
alternative values come first. Tell the user so before the next call.

## Choosing flags

`select_flags.py` chooses every proposal from the catalog, the relevance
policy and the evidence below. The entry skill adds what it knows only through
the findings, and explains each proposal to the user.

**The catalog.** The legal flags are those of
`flag_catalog.load_catalog(profile=profile)`: the config fields the profile
documents and every public frontend flag, each with its type and default, so a
proposal only ever sets a value other than the default. A catalog that cannot
be read (`FlagCatalogError`) stops the call with exit code 3: report it as a
catalog tooling error, with its message, and never conclude that no flag
exists.

**The relevance policy.** A compile is slow, so a flag is worth an iteration
only if it can plausibly change the compiled result for this model. The
catalog tags every flag with a `relevance` and a cited `exclusion_reason`:

| Relevance | Meaning | In the loop |
|---|---|---|
| `proposable` | may change the compiled result | a candidate |
| `needs-consent` | trades accuracy, or changes the deployment or runtime contract | never in autonomous mode; in `hitl` mode a candidate, listed in the proposal's `consent_required` with its trade-off, for the user to approve |
| `excluded` | in the profile's `EXCLUDED_FLAGS` or the run's `excluded_flags`, with its reason | never |

The candidates come from `proposable(catalog, objectives=<objectives>,
autonomous=<bool>)`, never from the raw catalog; it also leaves out a flag
whose `goal_conflicts` include one of the objectives. `excluded_flags(catalog)`
answers "why was this flag never tried?" with its relevance and cited reason.

**Graph evidence.** Every candidate needs evidence, in this model or in this
run's compiles, of something the flag acts on:

- the ONNX graph, before any compile: the op types of
  `model_ops.op_type_counts(<model>)` that a flag names in its name or
  description (`model_ops.keyword_hits(spec, op_types)`);
- the compiled graph: the op types the base iteration left on the CPU, from
  `offload_gap.offload_gap(<mlir>)` on its `*.chained_kernel.tosa.mlir`;
- a seed of the findings, or a lever of the profile (`LEVERS`) for one of the
  objectives.

A flag without evidence is no candidate, however promising its description
sounds. Op-type evidence only switches on a `bool` flag that is off by
default; any other value comes from a seed or a lever, within the range that
the flag's documentation gives.

**Iteration 0 and the fixed flags.** Iteration 0 is the baseline and changes
nothing. It is built in this order, each step replacing what the steps
before it set: the starting config; each user-set flag it lacks, at the
user's value; the profile's `ANALYSIS_SETTINGS`, which keep the evidence that
the loop reads after a compile; the required findings; and the protected
values, where a flag protected as unset is removed. Every flag of iteration 0
is fixed for the run, but the user-set flags only until the run stalls. Then
the run unlocks them once (see *Stop*), and their alternative values become
the first candidates: for a `bool` the opposite value; for an `int`,
`int64_t` or `str` the profile's lever values, then the catalog default, then
the seeds for that flag. A user-set flag without an alternative keeps its
value, and the report says so. An analysis setting, a required value or a
protected value replaces a different user-set value from iteration 0 on, and
the run reports each replacement, so a user cannot turn an analysis setting
off.

**Up to three flags per iteration.** Every later iteration changes up to
three flags (`FLAG_BUDGET`) of its base, the best iteration so far that
compiled, else iteration 0. That keeps the search interpretable, and no mode
widens it: `run_iteration.py` refuses more. A flag's value counts as tried
once an iteration changed it alone, or any iteration had it and it was not
one of several changes of that iteration. A value an iteration changed
together with other flags, and that the best config does not hold (the
iteration failed or did not become the best), is tried again alone: while
such values are left, each proposal is the first of them alone, before any
new combination, and such a value never joins another combination. Only the
fresh alternatives of unlocked user-set flags come before them.

**A lever that is always alone.** A profile can mark a lever `alone`. An
iteration that changes that flag changes no other flag of its base, so that a
change in the result is due to that flag only; the budget of three does not
matter for it. `select_flags.py` proposes it by itself when it is the best
candidate left. When better candidates rank ahead of it, they make a proposal
without it, which stops at the flag, and the flag is the proposal of the next
iteration. `run_iteration.py` refuses a proposal that changes such a flag
together with any other.

**Ranking.** The candidates rank, best first: the alternative values of the
unlocked user-set flags; the seeds; in an offload run, flags that name an op
type the base left on the CPU; flags that name an op type of the model; the
levers' values; flags that name those op types only by generic keywords.
Within a tier, a flag with more nodes behind it comes first, and a proposal
takes the first value of each flag.

**Offload: close the gap, do not tune generally.** Maximizing offload is a
coverage problem: what matters is which ops the compiler failed to place on
the NPU. So from iteration 1 on, the first evidence of an offload run is the
base iteration's offload gap: every op type still on the CPU, with the
compiler's own message for each. `offload_gap.classify_message` routes a
message only on markers it can cite; report an `unclassified` message as it
is, and do not invent a cause or a fix. The flags that the gap yields
(`offload_gap.match_gap_to_flags(gap, proposable(...))`) are a shortlist, not
a recommendation, because they match keywords in flag descriptions: read each
proposed flag's description, and say when its mechanism does not apply to the
op it cites. Before the first compile there is no gap; the op census is then
the evidence, and you label it as pre-compile evidence.

**Citations.** Each change of a proposal is a `FlagChange`: `flag`,
`source_path` (the flag's catalog anchor or documentation section),
`default`, `value` and `rationale`. Present each proposal with all five; a
change without a citation and a reason is incomplete.

## Compile and measure

`run_iteration.py` runs one iteration:

1. **Check.** Of the proposal it takes only `index`, `base_iteration`,
   `changes` and `declined`. Before anything compiles, it refuses with exit
   code 3: a proposal for another iteration, base or run; a change at
   iteration 0; a flag outside the catalog or held back by the relevance
   policy; a value of another type than its flag's; a change of a protected
   flag, an analysis setting, a user-set flag before the unlock, or any other
   flag of iteration 0; more than three changed flags; a set of flags that
   the run tried already; a proposal with neither changes nor declined
   changes. A hand-edited change of any other catalog flag is compiled, even
   when `select_flags.py` would not have proposed it.
2. **Compile.** It writes `iteration_<i>/<config file>` (the profile's
   `CONFIG_FILE`), the base config with the changes, which keeps every
   inherited frontend token as written, and `proposal.json`. Then it compiles with `compile_probe.py` in that
   directory, at the settings' `compile_depth` unless `--compile-depth` says
   otherwise: the cache dir is `iteration_<i>/<model stem>/`, the result
   `compile_probe.json` and the log `compile_probe.log`. A compile that runs
   longer than 8 hours is killed with its process group and recorded as
   failed; a process that left the group survives. Nothing is retried.
3. **Measure.** A full compile's offload is the offloaded share that its
   summary reports; a capability probe's (`extra_metrics.offload`) is the
   `offload_estimate` of its `compile_probe.json`: `gops_pct`, the share of
   the model's ops, estimated from the ONNX shapes, in the nodes it did not
   reject, else `ops_pct`, the share of nodes. Any full compile ranks above
   every probe.
   In a run with a board-timed objective, a full compile is followed by the board
   command (see *Inputs*) for at most 8 hours, logged to `board.log`; its
   timing, read from `board.timing_dir`, goes to `sdk_timing.json`. The
   `e2e_latency` is its `board_e2e_usec`, the end-to-end time, and the
   `npu_latency` its `npu_inference_ms` in microseconds (`npu_inference_usec`),
   the NPU time for the full input batch without host work. The SDK device
   timeline may cover only one dispatch; `npu_time_usec` retains that
   diagnostic and is never a fallback for the objective.
4. **Record.** It appends the record to `optimization_ledger.json`, never
   rewriting the records before it, decides whether the run stops (see
   *Stop*), and writes `iteration_<i>/result.json` (including
   `compile_duration_s` and `board_duration_s`, the seconds those commands
   ran),
   `iteration_<i>/report.txt` (the iteration's report, then one `not considered: <flag> because <reason>` line per catalog flag no iteration changed), `optimization_summary.json`, `best/<config file>` and `gap_report.json` (see *Outputs*). `result.json` holds the whole
   iteration: the proposal, the config it compiled, the results and the
   `stop_check` the decision was made on.

**Ranking.** `Ledger.best(objectives)` picks the best iteration, the one
`best/` holds: a compile above a failure, a full compile above a capability
probe, then the objectives in priority order. Each objective keeps the
iterations within its noise band of the best value among them, and the next
objective decides among those: offloads within 0.05 percentage points are
equal, and so are `e2e_latency` or `npu_latency` times within 2% of the best.
An iteration without a value for an objective drops out when another one
has a value. A run that requests `npu_latency` excludes iterations without
whole-batch NPU timing even if no iteration has it. This overrides an
objective ranked before it: with `["offload", "npu_latency"]` an iteration
with the highest offload but no whole-batch NPU time cannot be the best,
because offload ranks only the iterations that have the time. Older ledger entries
with only `npu_time_usec` still load, but are unmeasured for this objective.
A tie left after the last objective goes to the other time
when it was measured (the end-to-end time for `npu_latency`, the NPU time
for `e2e_latency`), then to the earlier iteration. The no-improvement streak
counts the same way: an iteration improves only when it becomes the new
best, ranked on every objective in priority order with its band, against the
best before it. So with `["offload", "npu_latency"]` a faster NPU time at
the same offload is an improvement, and a gain within the bands of the best
is not; a tie-break never is. The table's `delta` column still shows the
primary objective's gain, about 0 for a gain on a later objective.

**A failed compile is a result, not an error.** A `status` other than `ok` in
`compile_probe.json` is a failed iteration: it is recorded, its flags count as
tried, and the next proposal builds on the best iteration that compiled. Do
not retry it. When some partitions built and others fell back to the CPU, the
probe's `partial` goes onto the record: the pass summary's offload numbers and
`failed_partitions`. It is reported in the verdict and the gap report, but the
record stays failed, never the best and never an improvement.

**Reading failures for the user.** On every compile, at either depth, read
`failure_report` in `compile_probe.json` and translate it; do not paste raw
logs first:

1. `user_message`: one paragraph in plain language, on what broke and for
   whom it matters;
2. `actionable`: the next config or flag checks, tied to evidence;
3. `evidence`: the cited log lines and summary fields the paragraph rests on.

Never invent a fix the compiler did not state. The entry skill's SKILL.md
names where its product's compile leaves more evidence.

**Spills.** The `spills` of `gap_report.json` come from the spill report
(`DetailedSpillingAnalysis.csv`) under the best compiled iteration, else under
`spill_workdir`. With status `ok`, each spilling layer is in `fm_driven`, when
its spill reason is an FM-size L2 overflow, or in `other`, when it spills for
another known reason. With status `reason-column-missing`, the report lacks
the spill-reason column, so the FM-driven state is unknown and every layer is
in `unclassified`. With status `no-report` there was no report; then
`model_ops.estimate_fm_spill_candidates(<model>, <profile>.l2_bytes_per_column)`
estimates FM-driven spills from the ONNX shapes alone. Label what you derive
from it as a heuristic estimate, not as a fact from the report.

## Stop

`run_iteration.py` applies the stop rules after every iteration, with
`Ledger.evaluate_stop(objectives, criteria)`, and prints `should_stop` and
`reasons`. The record's `stop_check`, and for the last record the summary's
`final_stop_check`, keep them with the metrics they fired on. Stop when
`should_stop` is true, and quote the recorded reasons and numbers instead of
judging by eye whether an iteration improved.

| Reason | Fires when |
|---|---|
| `target-reached` | a full compile reached `targets.offload`, or a capability probe's estimate did (`best_offload_estimate_pct`, which leaves out a probe whose flags a full compile compiled); `--confirm-best` then compiles that probe at full depth, except when that probe is the baseline (iteration 0): then the goal is already met and `--confirm-best` is refused, so nothing more compiles |
| `no-improvement-limit` | `stop.max_no_improvement` iterations in a row did not become the new best, on any objective by more than its band (see *Ranking*), no value of a combination is left to try alone (`pending_single_flags` is 0), and no value of an `exhaust` lever is left to try (`pending_lever_values` is 0; a lever's values stop counting once `exhaust_misses` iterations in a row that changed its flag did not become the new best); while no compiled iteration has a value for the primary metric (nothing compiled, or no probe gave an estimate), values left to try do not hold it off |
| `max-iterations` | the run has `stop.max_iterations` iterations |
| `no-untried-flags` | no candidate is left (`untried_candidates` is 0) |
| `latency-not-measurable` | in a run with a board-timed objective, a board command failed, timed out or left no timing for one of its board-timed objectives |
| `all-failed` | never alone: it comes first, before the rule that fired, when nothing compiled |

- **A failed iteration never stops the run by itself**, the baseline
  included; only the stop rules do. After a failed baseline, the later
  iterations build on iteration 0's config.
- **When nothing compiled**, `reasons` starts with `all-failed`, and the rule
  after it says what that means. With `no-untried-flags`, compilation fails
  under all relevant flag combinations. With `no-improvement-limit` or
  `max-iterations`, nothing compiled in `<n>` iterations, and
  `<untried_candidates>` candidates were left; both numbers are in
  `final_stop_check.metrics` (`iterations`, `untried_candidates`).
- **`latency-not-measurable`** stops the run at the first board run that
  fails; nothing is retried. `board.log` and the record's `failure` say what
  failed.
- **`--confirm-best` decides anew only on a missed target.** It follows a
  stop, and exits 3 when the last record did not stop the run and flags are
  left to propose. Its record repeats the stop decision of the record before
  it, so `final_stop_check` keeps the reasons the run stopped for, and the
  run is over after it. When an `--exclude` after that record left nothing
  to propose, the stop rules decide once more and the record keeps their
  `no-untried-flags`. When the stop was `target-reached` and the full
  compile misses the target, the stop rules decide again, without the
  probe's estimate; if they do not stop the run, it goes on at full depth
  from the confirmed iteration until they fire again.
- **A stall unlocks the user-set flags once.** When the run would stop with
  reasons only from `no-improvement-limit` and `no-untried-flags`
  (`all-failed` may come with them), has never unlocked, and a user-set flag
  has an untried alternative value, it goes on: the record gets
  `unlocks_user_flags: true`, its `stop_check` keeps the reasons with
  `should_stop` false, and `run_iteration.py` prints
  `"unlocks_user_flags": true`. The no-improvement streak then counts only the
  iterations after that one. The next stall stops the run, as there is no
  second unlock, and `target-reached`, `max-iterations` and
  `latency-not-measurable` always stop it.
- **Bail out; never prune the model.** When every relevant combination fails,
  the run stops and says so; it does not churn through irrelevant flags. Never
  reduce or prune the ONNX model to a sub-network that compiles: that changes
  what is compiled and hides the real gap. For an unsupported op, report its
  name and the compiler's reason, from `gap_report.json`.
- When an offload target is not reached and ops remain on the CPU, summarize
  the residual gap from `gap_report.json`.

## Outputs

Every output of a run lies in the `run_dir` that both CLIs print: the work dir
itself for its first run, and `<work_dir>/run-NNN/` for a different run in the
same work dir. Read every output from there, and name that directory in the
final report. `run_iteration.py` writes them again after every iteration, so
they hold wherever the run stops.

| File | Holds |
|---|---|
| `run_identity.json` | what makes the run this run: the model (path and SHA-256), the device, the objectives, and the protected, fixed and user-set flags |
| `run_settings.json` | a copy of the settings file the run started from |
| `optimization_ledger.json` | one record per iteration, appended |
| `optimization_summary.json` | `status` (`compile-failed` when nothing compiled), `iterations`, `compiled_count`, `objectives`, `best` (`null` without an eligible winner), `optimization_goal` (the run's goal: its `objectives`, its `label`, e.g. `best by offload, then NPU time` for the default `DEFAULT_OPTIMIZATION_GOAL`, and `request`, the settings' `objectives_request`, `null` for the default goal), `default_goal_best` (the full compile `best_for_goal` ranks first on the default goal, see *Ranking*, for comparison with a run on another goal: its `index`, `flags`, `npu_inference_usec`, diagnostic `npu_time_usec`, `board_inference_usec`, `npu_offload_pct` and `config` path; `null` when none has whole-batch timing), `final_stop_check`, `records` and `user_flags` |
| `best/<config file>` | the config of the best iteration that compiled, under the profile's `CONFIG_FILE` name |
| `gap_report.json` | what the best compiled iteration leaves undone: `offload_gap` (each op type left on the CPU, with the compiler's messages and their routes, including the nodes no partition holds, which `graph_partition_trace.csv` marks `Not supported`), `residual_cpu_ops`, `spills` (see *Compile and measure*), the model's `custom_ops`, and `partial`, the latest partial compile when nothing compiled, with each failed partition's nodes |
| `final_report.md` | written by `final_report.py` when the run ends, never by the loop: the goal's label and the user's words that asked for it, the iteration table, the best config and, for a run on another goal that ran the board, the `default_goal_best` config under *Best by offload, then NPU time (default goal)* (path, metrics, every flag and where each changed one came from), one `ACHIEVED` / `PARTIALLY` / `NOT ACHIEVED` line per objective, the stop reason from `final_stop_check`, the `user_flags`, the excluded flags with who excluded them (run settings, the user during the run, the profile), and the `--notes` Markdown as *Analysis*. A verdict compares the best with iteration 0 (or the first iteration with the value) within the bands of *Ranking*: `offload` is ACHIEVED at `targets.offload` (without a target, at 100%) and PARTIALLY when it beats iteration 0; a time is ACHIEVED when it beats iteration 0; `compile` when a config compiled |
| `iteration_<i>/` | `proposal.json`, `<config file>`, `compile_probe.json`, `compile_probe.log`, `result.json`, `report.txt` (the printed report, then the `not considered` lines), the cache dir `<model stem>/`, and in a run with a board-timed objective `board.log` and `sdk_timing.json` |
| `run_notes.md` | the agent's notes, written with `run_notes.py`: the entry skill's rules, then the run log of its settings, proposals, failures, exclusions and decisions |

`ledger.load_ledger("<run_dir>/optimization_ledger.json").summary_table(objectives)`
gives one line per iteration: its `delta` column is the primary objective's
gain over the best before the iteration (whether it improved is decided on
every objective, see *Ranking*). The `npu_us` column is the whole-batch NPU
time (`n/a` if the trace only gives diagnostic timing), and `npu_delta` is
its percent change against the first whole-batch measurement. Offload
marked `*` is a capability probe's estimate.

**What became of the user-set flags.** The summary's `user_flags` accounts for
each flag of the user's own config but its device, once, judged by the best
compiled config:

- `replaced_at_start`: `{flag, from, to, by}` for each user value that an
  analysis setting (`by: "analysis"`), a required value (`"required"`) or a
  protected value (`"protected"`) replaced in iteration 0; `to` is `null` for
  a flag protected as unset;
- `changed`: `{flag, from, to, iteration}` for each flag that the best config
  sets to another value than the run started with (`to` is `null` when it
  removed the flag), with the iteration that set it; empty when nothing
  compiled;
- `kept`: `{flag, value, why}` for every other user-set flag. `why` says that
  a required or protected value pins it at the user's own value, that it is
  an analysis setting the user set to its value, which every iteration keeps,
  that no alternative value is known, that the run never stalled and so never
  unlocked the flags, that the alternatives it tried did not beat the best or
  did not compile, or that it stopped before it tried one.

That `kept` is the outcome of the run. `select_flags.py --report-only` reports
`user_flags` too, before anything is decided: whether they are `locked`, their
values, the replacements and their `alternatives`, and a `kept` that lists only
the flags with no alternative value at all.

## Hand-offs the template offers

When `run_iteration.py` prints `handoff_due`, the stop decision itself is
unchanged (`should_stop` / `reasons` stay as printed). The entry skill follows
this section before confirm-best / the Final Report.

While the flag loop is still running, the same guards (profile, skill
installed, non-empty `dtype_gap`, model not finished) may also print
`handoff_warn`: an early HITL notice that a dtype gap is present. Ordinary
flag trials **continue**; `handoff_warn` does not consume the later offer,
does not write `offered.json`, and does not record a summary `handoff`
entry. `handoff_due` is still printed only when the loop stops with the gap
still present.

0. **Guards.** The offer appears only when the profile lists the hand-off in
   `TEMPLATE_HANDOFFS`, the skill is installed next to this template, the loop
   has stopped after ordinary flag trials, the gap report has a non-empty
   `dtype_gap`, and this model was not finished for that hand-off before
   (terminal summary outcome, or `handoffs/<name>/offered.json` written when
   that outcome was recorded). A bare summary `outcome: offered` does **not**
   block: if the printed `handoff_due` was missed, the next stop may offer
   again. Without `handoff_due`, follow the loop exactly as before.
1. **Consent, always.** In a human-in-the-loop run, ask the user (name the
   hand-off, the dtype gap it addresses, that it is costly) before anything
   runs. An unattended run runs it only when the user listed it in
   `auto_run_handoffs` at the interview, else skips it. Declined, skipped,
   failed or not installed: record the terminal outcome on the summary's
   `handoff` entry (via `value_range_chains.record_handoff_outcome`, which
   also writes `offered.json`) and continue with the stop as printed
   (confirm-best, Final Report) exactly as without the hand-off.
2. **Run the skill** named in `handoff_due` with the printed model, best
   config, `fe_flags` and `result_dir`, and decide **per uncovered chain**,
   not per model (a model can hold both kinds). Prefer the template helper
   `value_range_driver.py` (after consent): it calls the sibling skill's
   analyze/apply API, applies proven recipes only when rewrite is allowed,
   runs an eligible HSI trial, reruns analyze with confirmed guarantees when
   HSI leaves a chain uncovered, attributes coverage gains, and records
   rewrite-only / hsi-only / keep-both plus any
   `use-hsi-json-file=<absolute path>` protected flag. For a staged plan,
   follow `after_pre_rewrites` to the final stage for the outstanding
   requests.
   - **Rewrite consent (separate from hand-off consent and guarantees).**
     Before any `apply_rewrite_plan` / `--allow-rewrite`, ask whether
     rewriting the ONNX model is acceptable (new graph beside the original;
     public inputs/outputs stay the same). Hand-off consent,
     `auto_run_handoffs`, and input guarantees alone are **not** rewrite
     consent. Unattended: rewrite only when the prompt explicitly allows
     model rewriting (pass `--allow-rewrite` / `allow_rewrite=True`). HSI
     trials do not need rewrite consent.
   - **Proven chain:** if rewrite is allowed, apply its recipes now,
     without waiting for other chains; otherwise leave them waiting and
     report that rewrite was not consented.
   - **Conditional chain** (`input_requirements`, `input_queries`,
     `input_contract_alternatives`): ask for a guarantee about ALL valid
     inputs; representative tensors may only help the user propose one, and
     the analyzer gets a bound only after the user confirms it. With it
     confirmed: run an HSI `hw_dtype` trial on the ORIGINAL model plus
     `fe_flags` only if a dtype represents every legal input losslessly AND
     gives a range sufficient for the proof; otherwise, or if HSI leaves the
     chain uncovered, rerun the analyzer with the confirmed interval and —
     only if rewrite is allowed — apply what it proves. Without the
     guarantee: leave the chain on the CPU, report.
   When rewrite is allowed, apply all proven recipes in one rewritten model,
   then recompile with the same `fe_flags` and keep it only if the intended
   nodes are gained and nothing regresses elsewhere.
3. **Resume.** A rewritten model starts a new run (`run-NNN`) with
   `run_settings.py new --replace`, the model replaced and the best config as
   `--config`. HSI results: the hand-off writes the HSI file itself into
   `result_dir` (do not call an experimental HSI override skill), and the
   next run protects the frontend flag `use-hsi-json-file=<absolute path>`.
   When one chain is covered by HSI and another by a rewrite, keep both: the
   rewritten model keeps the public inputs, so the same HSI file still binds;
   recompile the rewritten model WITH that flag and keep the pair only if
   both chains stay covered and nothing regresses. The original run's
   outputs (ledger, summary, `best/`) are never rewritten. Never hand the
   same model to the hand-off twice.

## Rules

- Never start this skill on its own; an entry skill reads it and supplies the
  inputs above.
- The template never asks the user anything and starts no skill except through
  a hand-off it offers, which runs only with the user's consent; the entry
  skill does the asking and runs it.
- Run the loop with `select_flags.py` and `run_iteration.py`. Do not write
  your own ledger writer, and never edit a ledger by hand: `run_iteration.py`
  appends each record, and a record from elsewhere goes in with
  `ledger.py record`, which never rewrites the records before it.
- Never reduce or prune the ONNX model to force a compile (see *Stop*).
- Product data comes from the profile only: no product name, compiler artifact
  name or device appears in this skill.
