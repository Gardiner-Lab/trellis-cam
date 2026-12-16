# 04 - Workspace reorganization: three group folders

Date of the work: 2026-12-16.
Workspace: `/Users/Gardi004/Documents/Trellis-Projects`.

The 15 Trellis repos and one data folder used to sit side by side.
They now sit in three group folders: `Trellis Cam/`, `Trellis Tools/` and `Trellis Badge/`.
This document says what was done, what broke, how it was fixed, and how to do it again.

## How to read this document

Two kinds of statement appear here.

- **Verified**: checked on disk while writing this document, on 2026-12-16 at about 13:45 CET. The command is shown.
- **From the session notes, not re-verified**: what the session that did the move recorded. The state before the move no longer exists, so it cannot be checked again. The same holds for steps whose intermediate state is gone (for example the `.old` venv copies).

Other sessions were working in the workspace while this was written.
Some values in "Current state" changed between two checks a few minutes apart. Those are marked.

## 1. Before and after

### Before (from the session notes, not re-verified)

```
Trellis-Projects/
├── .claude/
├── CLAUDE.md
├── README.md
├── Trellis-Tools/
├── dnakit/
├── genome-browser/
├── hpc-terminal/
├── lab-booking/
├── lab-map/
├── lab-notebook/
├── lab-stocks/
├── moclo-library-tool/
├── moclo-next/
├── plasmid-editor/
├── seed-bank/
├── trellis-badge/
├── trellis-cam/
├── trellis-cam-data/      (plain data, not a repo)
└── trellis-common/
```

15 git clones, one data folder, two Markdown files and `.claude/`.

### After (verified)

```
Trellis-Projects/
├── .claude/
│   └── settings.local.json
├── CLAUDE.md
├── README.md
├── Trellis Badge/
│   └── trellis-badge/
├── Trellis Cam/
│   ├── trellis-cam/
│   └── trellis-cam-data/      (plain data, not a repo)
└── Trellis Tools/
    ├── Trellis-Tools/         (the suite repo)
    ├── dnakit/
    ├── genome-browser/
    ├── hpc-terminal/
    ├── lab-booking/
    ├── lab-map/
    ├── lab-notebook/
    ├── lab-stocks/
    ├── moclo-library-tool/
    ├── moclo-next/
    ├── plasmid-editor/
    ├── seed-bank/
    └── trellis-common/
```

Verified with:

```sh
cd /Users/Gardi004/Documents/Trellis-Projects
find . -mindepth 1 -maxdepth 2 -not -name .DS_Store | LC_ALL=C sort
```

Counts: 13 repos in `Trellis Tools/`, 1 in `Trellis Badge/`, 1 repo and 1 data folder in `Trellis Cam/`. 15 repos in total, as before.

### Why this grouping

The layout was the owner's choice (from the session notes). The reasons that can be read from the workspace itself:

| Group | Contents | Reason |
| --- | --- | --- |
| `Trellis Tools/` | The `Trellis-Tools` suite repo, the 10 suite tools, `trellis-common`, `dnakit` | These belong together technically. The suite repo pins each tool's image. `docker-compose.local.yml` and `install.sh` reach the tools by relative path (`../plasmid-editor` and so on). The two libraries are used by the tools. Keeping them all siblings keeps those paths working. |
| `Trellis Cam/` | `trellis-cam`, `trellis-cam-data` | The camera is standalone: no connection to the suite. Its data folder is used only by it, so the two sit together. |
| `Trellis Badge/` | `trellis-badge` | The badge is standalone hardware, also with no connection to the suite. |

The top-level `README.md` says the same: "Badge and Cam. Both are standalone".

### Timing (from the session notes, not re-verified)

The move was held back until a running job that used `trellis-cam` had finished.
Moving a folder under a running job can break it: the job's absolute paths stop existing.

## 2. The procedure, as a checklist

Use this for the next reorganization. Run everything from the workspace root unless a step says otherwise.

```sh
cd /Users/Gardi004/Documents/Trellis-Projects
SNAP="/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam/docs/walkthroughs/scripts/workspace/repo-snapshot.sh"
```

### Step 1 - Pre-checks

**1a. The top level is what you expect.**

```sh
ls -A
```

Compare it with the list you plan to move. Stop if there is a folder you did not expect.

**1b. No process is working inside the folders.**

```sh
lsof -a -d cwd -Fpcn 2>/dev/null | paste - - - - | grep 'Trellis-Projects'
```

This lists every process whose working folder is inside the workspace. Tested while writing: it printed the sessions that were active then (shells, a Python process in `Trellis Tools/moclo-library-tool`, and others).
Your own terminal will be in the list. Anything else (a training run, a test run, a server) must finish first.

**1c. No Docker container depends on the folders.**

```sh
docker compose ls
docker ps -a -q | xargs -I{} docker inspect {} --format \
  '{{.Name}}|{{index .Config.Labels "com.docker.compose.project.working_dir"}}|{{range .Mounts}}{{if eq .Type "bind"}}{{.Source}} {{end}}{{end}}' \
  | grep 'Trellis-Projects'
```

The first command shows the running compose projects and where their compose files are.
The second prints every container (running or stopped) whose compose folder or bind mount is under the workspace. No output means nothing depends on it.

Verified now: the running compose projects are `cvat` (`/Users/Gardi004/cvat`), `litellmproxy` (`/Users/Gardi004/Documents/litellmproxy`) and `maestro` (`/Users/Gardi004/Documents/maestro/maestro`). The second command prints nothing. This matches what the session recorded before the move.

**1d. Source and target are on the same filesystem.**

```sh
df . | tail -1
```

A move inside one folder tree on one volume is a rename. Nothing is copied and nothing is deleted. If you move to another volume, `mv` copies and then deletes: use a different procedure for that.

### Step 2 - Snapshot

```sh
"$SNAP" --no-path . > /tmp/before.tsv
cat /tmp/before.tsv
```

`repo-snapshot.sh` prints one line per folder: name, branch, full HEAD, number of status lines, a SHA-1 of the `git status --porcelain` text, and the number of stashes. A plain data folder gets a file count instead.
`--no-path` leaves the path out, so the lines stay the same when a folder moves.

The session that did the move recorded `git status --short` and `git rev-parse HEAD` for each repo by hand (from the session notes). The script does the same in one command.

If a data folder is large, also keep a file list:

```sh
find trellis-cam-data -type f ! -name .DS_Store | wc -l
```

### Step 3 - Move

```sh
mkdir "Trellis Cam" "Trellis Tools" "Trellis Badge"

mv trellis-cam trellis-cam-data "Trellis Cam/"
mv trellis-badge "Trellis Badge/"
mv Trellis-Tools dnakit genome-browser hpc-terminal lab-booking lab-map \
   lab-notebook lab-stocks moclo-library-tool moclo-next plasmid-editor \
   seed-bank trellis-common "Trellis Tools/"
```

These are the commands that give the layout above. The session notes say plain `mv` was used; the exact command lines were not kept, so treat these as a reconstruction.
Do not use `cp` followed by `rm`. Do not use Finder for this: it is the same rename, but there is no record of what you did.

### Step 4 - Verify

```sh
"$SNAP" --no-path . > /tmp/after.tsv
diff /tmp/before.tsv /tmp/after.tsv && echo IDENTICAL
```

`IDENTICAL` means every repo has the same branch, the same commit, the same uncommitted work and the same stashes as before, and every data folder has the same number of files.

Result on the day (from the session notes, not re-verified): identical for all 15 repos, including uncommitted work that `trellis-cam` had at the time. `trellis-cam-data` had 3655 files before and after.

### Step 5 - Fix-ups

A move does not change file contents. Anything that stores an absolute path is now wrong.
Section 3 lists what to look for and how to fix each kind. In short:

1. Search for the old absolute path (section 3.1).
2. Fix data files that store it (section 3.2).
3. Rebuild virtual environments (section 4).
4. Update `README.md` and `CLAUDE.md` at the top level (section 3.6).
5. Run each affected repo's tests.

## 3. What broke, how to detect it, how it was fixed

### 3.1 Finding stale absolute paths

Set the old path once. Use the shortest text that only matches old locations:

```sh
cd /Users/Gardi004/Documents/Trellis-Projects
OLD='Trellis-Projects/trellis-cam'
```

This matches both `…/Trellis-Projects/trellis-cam/` and `…/Trellis-Projects/trellis-cam-data/`. It does not match the new `…/Trellis-Projects/Trellis Cam/…`.

**Virtual environments.** Find them all, then count stale files in each `bin/`:

```sh
find . -maxdepth 4 -name pyvenv.cfg | while IFS= read -r cfg; do
  v=$(dirname "$cfg")
  printf '%s stale files in bin: %s\n' "$v" "$(grep -rIl "$OLD" "$v/bin" | wc -l | tr -d ' ')"
done
```

To see the path each one will activate to:

```sh
find . -maxdepth 5 -path '*/bin/activate' -exec grep -H "VIRTUAL_ENV=" {} \;
```

**Data files and everything else.** Search the whole workspace, skipping git internals and environments:

```sh
grep -rIl --exclude-dir=.git --exclude-dir=.venv --exclude-dir=.venv-train \
  --exclude-dir=venv --exclude-dir=node_modules "$OLD" .
```

**Tracked files in the repos.** Any absolute workspace path committed to a repo is a problem on every machine, not only after a move:

```sh
for d in */*/; do
  [ -d "$d/.git" ] && (cd "$d" && git grep -Il 'Documents/Trellis-Projects' | sed "s|^|$d|")
done
```

Verified now: this prints nothing. No repo has a tracked file with an absolute workspace path.

### 3.2 YOLO `data.yaml` files (fixed)

Five files in `trellis-cam-data` store an absolute `path:` to their own folder:
`pots`, `pots_0005`, `pots_sam`, `pots_sam_v2`, `pots_0005_sam_v2`.
After the move they pointed at a folder that no longer existed. Training would fail to find the images.

Detect:

```sh
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam"
grep -n 'path:' trellis-cam-data/*/data.yaml
grep -l 'Trellis-Projects/trellis-cam' trellis-cam-data/*/data.yaml   # no output = fixed
```

Fix that was run, inside `Trellis Cam` (from the session notes):

```sh
sed -i '' 's|Trellis-Projects/trellis-cam-data|Trellis-Projects/Trellis Cam/trellis-cam-data|' trellis-cam-data/*/data.yaml
```

`sed -i ''` is the macOS form. On Linux write `sed -i` without the empty quotes.

Verified now: all five files read

```
path: /Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam-data/<folder>
```

and none contains the old path. All five were last changed on 2026-12-16 at 09:56.
The value is not quoted in the YAML. That is valid: a plain YAML value may contain a space.

### 3.3 The two virtual environments in trellis-cam (rebuilt)

`trellis-cam` has two environments, both made with uv, both Python 3.12.12:

| Environment | Packages | Use |
| --- | --- | --- |
| `.venv` | 18 | Tests and desktop tools |
| `.venv-train` | 21 | Training (torch, torchvision) |

What broke (from the session notes, not re-verified):

- `bin/activate` set `VIRTUAL_ENV` to the old path.
- Entry-point scripts such as `bin/pytest` named the old interpreter path. Running `.venv/bin/pytest` gave "bad interpreter".
- `.venv/bin/python -m pytest` still worked. `bin/python` is a symlink to the uv-managed Python outside the workspace, and Python finds the environment from where the symlink is.

So a moved venv half works. That is a trap: some commands succeed and others fail.
The fix was a rebuild. Section 4 has the full procedure.

### 3.4 Run logs in the data folder (left alone)

Three files record the command line of the run that made them, in `info.command`:

- `trellis-cam-data/pots_sam/boxes_sam.json`
- `trellis-cam-data/pots_sam_v2/boxes_sam.json`
- `trellis-cam-data/pots_0005_sam_v2/boxes_sam.json`

Verified now: each still holds old paths, for example

```
… /Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop/trellis_pots/sam_label.py
  /Users/Gardi004/Documents/Trellis-Projects/trellis-cam-data/pots_sam/images …
```

These were left as they are on purpose. They are a record of what was run, and that is where the files were at the time.
To re-run such a command, replace `Trellis-Projects/trellis-cam` with `Trellis-Projects/Trellis Cam/trellis-cam` and quote each path.

Show them with:

```sh
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam-data"
python3 -c "
import json, glob
for f in sorted(glob.glob('*/boxes_sam.json')):
    print(f); print('  ', json.load(open(f))['info']['command'])
"
```

### 3.5 Relative paths between suite repos (not broken)

`Trellis-Tools/docker-compose.local.yml` and `Trellis-Tools/install.sh` use sibling paths as defaults, for example `${EDITOR_SRC:-../plasmid-editor}`.

Verified now: the nine siblings they name all exist next to `Trellis-Tools` inside `Trellis Tools/`:
`moclo-library-tool`, `plasmid-editor`, `lab-notebook`, `seed-bank`, `lab-stocks`, `lab-booking`, `lab-map`, `genome-browser`, `hpc-terminal`.

```sh
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Tools/Trellis-Tools"
grep -n '\.\./' docker-compose.local.yml install.sh
for s in moclo-library-tool plasmid-editor lab-notebook seed-bank lab-stocks \
         lab-booking lab-map genome-browser hpc-terminal; do
  [ -d "../$s/.git" ] && echo "ok ../$s" || echo "MISSING ../$s"
done
```

Only the existence of the folders was checked. `make local` was not run.

Rule for the next move: repos that reach each other with `../name` must stay in the same folder.

### 3.6 Top-level README.md and CLAUDE.md (updated)

Verified now, by reading both files:

| Change | README.md | CLAUDE.md |
| --- | --- | --- |
| Describes the three group folders | yes | yes |
| Says to quote paths because of the space | yes | yes |
| Pin path is `Trellis Tools/Trellis-Tools/docker-compose.yml` | yes | yes |
| New repos go into the matching group folder | - | yes |
| Row for `trellis-cam-data` | yes | - |
| Update loop uses `*/*/` | yes | - |

Both files were last changed on 2026-12-16 at 09:56.

### 3.7 Workspace settings (not broken)

`.claude/settings.local.json` has one path: `Edit(/Users/Gardi004/Documents/Trellis-Projects/**)`.
That is the workspace root, which did not move. Verified now.

### 3.8 Summary

| Thing | Broken by the move? | How to detect | Action |
| --- | --- | --- | --- |
| Git repos (commits, uncommitted work, stashes) | No | `repo-snapshot.sh` before and after | None |
| `data.yaml` absolute `path:` | Yes | `grep -n 'path:' */data.yaml` | `sed` (3.2) |
| uv virtual environments | Yes, partly | `grep -rIl "$OLD" <venv>/bin` | Rebuild (4) |
| `boxes_sam.json` run logs | Stale, harmless | `grep -rIl "$OLD" .` | Left as history |
| `../sibling` paths in the suite | No | Check the siblings exist | Keep suite repos together |
| Top-level README.md, CLAUDE.md | Out of date | Read them | Rewritten |
| `.claude/settings.local.json` | No | Read it | None |
| Docker containers | No | `docker inspect` (step 1c) | None |

## 4. Rebuilding a virtual environment after a move

A venv cannot be moved. Rebuild it in the new place with the same packages.
Do one environment at a time. The commands below use `.venv`; repeat with `.venv-train`.

The commands in 4.1 are from the session notes. They were not run again for this document, because that would rebuild the environments. The checks in 4.2 were run again, except where marked.

### 4.1 Rebuild

```sh
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam"

# 1. Record the exact package set. This works even on a moved venv,
#    because it goes through bin/python and not through an entry-point script.
uv pip freeze --python .venv/bin/python > freeze.txt

# 2. Keep the old one until the new one is proven.
mv .venv .venv.old

# 3. Make a new one with the same Python.
uv venv --python 3.12.12 .venv

# 4. Install the same versions.
uv pip install --python .venv/bin/python -r freeze.txt

# 5. Compare the package sets. No output from diff = identical.
uv pip freeze --python .venv/bin/python | diff freeze.txt - && echo SAME PACKAGES
```

Use a different freeze file for each environment (for example `freeze-train.txt`), and delete the freeze files when you are done so they do not show up in `git status`.

Find the Python version to use in the old environment's `pyvenv.cfg` (`version_info = 3.12.12`).

If a package was installed in editable mode (`pip install -e`), `freeze.txt` has a line with an absolute path. Check with `grep -n ' @ file://\|^-e ' freeze.txt` and fix those lines by hand before installing. No such package was reported for these two environments (from the session notes).

### 4.2 Verify

| Check | Command | Result |
| --- | --- | --- |
| Entry-point script runs | `.venv/bin/pytest --version` | `pytest 9.2.0` (verified) |
| `activate` points to the new path | `grep -n "VIRTUAL_ENV=" .venv/bin/activate` | `…/Trellis Cam/trellis-cam/.venv` (verified, both environments) |
| Activation works in a shell | `bash -c 'source .venv/bin/activate && echo "$VIRTUAL_ENV" && command -v pytest'` | New path, and `pytest` from `.venv/bin` (verified) |
| No stale path in `bin/` | `grep -rIl 'Trellis-Projects/trellis-cam' .venv/bin \| wc -l` | `0` (verified, both) |
| Package count | `uv pip freeze --python .venv/bin/python \| wc -l` | `.venv` 18, `.venv-train` 21 (verified) |
| Python version | `cat .venv/pyvenv.cfg` | `version_info = 3.12.12`, `uv = 0.9.7` (verified, both) |
| Training stack imports | `.venv-train/bin/python -c "import torch,torchvision;print(torch.__version__,torchvision.__version__,torch.backends.mps.is_available())"` | `2.15.0 0.29.2 True` (verified) |
| Package sets identical to the old ones | step 5 above | Identical (from the session notes; the old copies are gone) |
| Full test suite | `.venv/bin/pytest -q` | See below |

**Test suite.** The session recorded 726 passed, 14 skipped, 1 failed after the rebuild.
Run again for this document:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
```

Result: **731 passed, 14 skipped, 1 failed** in about 2 minutes.
The difference of 5 is explained: an untracked file, `tests/test_leaves_batches.py`, was added later in the day and holds exactly 5 tests (`--collect-only` confirms). 726 + 5 = 731.
The one failure is the same test as before:
`tests/test_labels.py::LabelGenerationTest::test_long_names_are_never_truncated`.
The session notes call it a known Mac-only failure. Its cause was not looked into here.

The two extra options only stop pytest and Python from writing cache files. They are not needed in normal use.

### 4.3 Clean up

Only after every check passes:

```sh
rm -rf .venv.old .venv-train.old
rm freeze.txt
```

Verified now: no `.venv*.old` folder and no freeze file is left in `trellis-cam`.

### 4.4 Why a path with a space works

A script's first line (`#!…`) cannot hold a path with a space. uv knows this. It writes entry-point scripts with a small shell wrapper. Verified in `.venv/bin/pytest`:

```
#!/bin/sh
'''exec' '/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam/.venv/bin/python' "$0" "$@"
' '''
```

`/bin/sh` starts, then `exec` runs the quoted interpreter path. So `bin/pytest` works under `Trellis Cam/`.

pip does the same. Verified in `Trellis Tools/moclo-library-tool/venv/bin/pytest`, an environment made with `python3 -m venv` (see section 5.5).

Tools that write a plain `#!/path/to/python` line will not work under a folder with a space. If you meet one, call it as `python -m <tool>`.

## 5. Current state

Checked on 2026-12-16, 13:43-13:50 CET.

### 5.1 Tree, two levels deep

See "After" in section 1. `Trellis Cam/` also holds a `.DS_Store` file made by Finder.

### 5.2 Repos

From `repo-snapshot.sh .` and the update-loop test in section 6.2:

| Group | Repo | Branch | HEAD | Versus origin | Working tree |
| --- | --- | --- | --- | --- | --- |
| Trellis Badge | trellis-badge | main | `b4f2ba4` | level | clean |
| Trellis Cam | trellis-cam | pot-detection | `0c8cdda` | level | 3 untracked entries (see 5.3) |
| Trellis Tools | Trellis-Tools | main | `18df433` | level | 4 modified files (see 5.5) |
| Trellis Tools | dnakit | main | `e5f1ee0` | level | clean |
| Trellis Tools | genome-browser | main | `e21ab51` | level | clean |
| Trellis Tools | hpc-terminal | main | `9bbe59d` | level | clean |
| Trellis Tools | lab-booking | main | `e22cb96` | level | clean |
| Trellis Tools | lab-map | main | `dd2fecc` | level | clean |
| Trellis Tools | lab-notebook | main | `57a38b8` | level | clean |
| Trellis Tools | lab-stocks | main | `0b1f5a3` | level | clean |
| Trellis Tools | moclo-library-tool | main | `bc6cc6e` | level | clean (see 5.5) |
| Trellis Tools | moclo-next | main | `4f726f2` | level | clean |
| Trellis Tools | plasmid-editor | main | `dc85ff9` | level | clean |
| Trellis Tools | seed-bank | main | `ca336ba` | level | clean |
| Trellis Tools | trellis-common | main | `8dba4f6` | level | clean |

"Level" means `git status -sb` shows no `ahead` or `behind` against the remote-tracking branch as last fetched. Nothing was fetched or pulled for this document, so new commits on GitHub would not show.
No repo has a stash.

### 5.3 trellis-cam

Branch `pot-detection`. Last three commits:

```
0c8cdda 2026-12-16 12:12 Per-pot crops: default margin 0
3502c77 2026-12-16 12:12 SAM pot labeller: robust to camera distance and pot rotation
badf398 2026-12-15 17:13 Pot detection, per-pot crops and timelapse on the Pi; one flat photo folder
```

Both of today's commits, `3502c77` and `0c8cdda`, are on `origin/pot-detection` (`git branch -r --contains`). Local and remote-tracking branch are at the same commit (`git rev-list --left-right --count origin/pot-detection...HEAD` gives `0 0`).
The other walkthroughs in this folder describe what those commits contain.

Untracked at the time of the check:

```
?? desktop/trellis_leaves/
?? docs/walkthroughs/
?? tests/test_leaves_batches.py
```

`docs/walkthroughs/` is this set of documents. The other two are later work from the same day.

### 5.4 Stale-path confirmation

| Where | Command | Result |
| --- | --- | --- |
| `trellis-cam/.venv/bin/` | `grep -rIl 'Trellis-Projects/trellis-cam' .venv/bin \| wc -l` | 0 files |
| `trellis-cam/.venv-train/bin/` | `grep -rIl 'Trellis-Projects/trellis-cam' .venv-train/bin \| wc -l` | 0 files |
| Whole of both venvs (text files) | `grep -rIl 'Documents/Trellis-Projects/trellis-cam' .venv .venv-train \| wc -l` | 0 files |
| Five `data.yaml` files | `grep -l 'Trellis-Projects/trellis-cam' */data.yaml` | none |
| Tracked files in all 15 repos | `git grep -Il 'Documents/Trellis-Projects'` | none |

Files that do still contain the old path (found with the workspace-wide search in 3.1):

- The three `boxes_sam.json` run logs. Expected, see 3.4.
- Eight helper scripts under `docs/walkthroughs/scripts/pot-detection/` in this folder (`raw.py`, `online.py`, `cmp_runs.py`, `lowscore.py`, `dbg2.py`, `leaf.py`, `leaf_ana.py`, `ana.py`). They belong to another walkthrough and were not changed here. If they are meant to be run again, their paths need `Trellis Cam/` added. If they are kept as a record of what was run, they are fine as they are.

### 5.5 Things that differ from the session's summary

- **trellis-cam-data has grown.** The 3655 files are still there: the five `pots*` folders hold 767 + 241 + 358 + 1142 + 1147 = 3655 files (`.DS_Store` not counted). The folder now also holds `Timelapse data/` (about 6466 files, in `001_0002` to `001_0005`) and `leaves/` (322 files), added after the move. The total was about 10443 and was still changing during the checks. The `trellis-cam-data` row in `README.md` describes only the `pots*` folders.
- **A third virtual environment exists.** `Trellis Tools/moclo-library-tool/venv` was made after the move with `python3 -m venv` (Python 3.13.9 from miniconda). Its paths are the new ones and its `bin/` has no stale path. It is ignored by git.
- **Other work is going on in `Trellis Tools/`.** During the checks, `moclo-library-tool` went from `e0e6cec` with 18 changed files to a new commit `bc6cc6e` ("Release 1.30.0 …", 13:41) with a clean tree, level with `origin/main`. `Trellis-Tools` has 4 modified files (`CHANGELOG.md`, `backup/app.py`, `docker-compose.yml`, `portal/portal.py`). Neither is part of the reorganization.
- **Test count.** 731 passed now against 726 in the notes. Explained in 4.2.

## 6. Working with the new layout

### 6.1 Quote every path

The group folder names contain a space.

```sh
cd "Trellis Tools/lab-notebook"                     # right
cd Trellis\ Tools/lab-notebook                      # also right
cd Trellis Tools/lab-notebook                       # wrong: two arguments
```

In scripts, always write `"$d"` and never `$d`. Read lists of paths line by line:

```sh
find . -maxdepth 4 -name pyvenv.cfg | while IFS= read -r f; do echo "$f"; done
```

Do not pipe paths through `awk '{print $NF}'` or `xargs` without `-I{}`: they split at the space. This happened while writing this document: `lsof … | awk '{print $NF}'` printed `Tools/moclo-library-tool` in place of the full path.

In YAML, a plain value may contain a space (`path: /…/Trellis Cam/…`). On a command line it may not.

### 6.2 Updating all clones

From the workspace root (this is the loop in `README.md`):

```sh
for d in */*/; do [ -d "$d/.git" ] && (cd "$d" && echo "== $d" && git pull --ff-only); done
```

`*/*/` is every folder two levels down. The `.git` test skips `trellis-cam-data`. The quotes around `$d` handle the space.

Tested for this document with `git status -sb` in place of the pull. Nothing was pulled:

```sh
for d in */*/; do [ -d "$d/.git" ] && (cd "$d" && echo "== $d" && git status -sb | head -1); done
```

It visited all 15 repos and skipped `Trellis Cam/trellis-cam-data/`. Output, shortened:

```
== Trellis Badge/trellis-badge/
## main...origin/main
== Trellis Cam/trellis-cam/
## pot-detection...origin/pot-detection
== Trellis Tools/Trellis-Tools/
## main...origin/main
…
== Trellis Tools/trellis-common/
## main...origin/main
```

`git pull --ff-only` refuses to merge. If a repo has local commits that the remote does not have, it stops with an error for that repo and the loop goes on to the next one. Uncommitted changes are kept if they do not touch the same files.

### 6.3 A quick health check

```sh
cd /Users/Gardi004/Documents/Trellis-Projects
"Trellis Cam/trellis-cam/docs/walkthroughs/scripts/workspace/repo-snapshot.sh" .
```

One line per folder. A status count of `0` means clean. The SHA-1 `da39a3ee…` is the checksum of empty text, so it also means clean.

### 6.4 Adding a new repo

Clone it into the matching group folder and add a row to the top-level `README.md`:

```sh
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Tools"
git clone https://github.com/Gardiner-Lab/<name>.git
```

A suite tool must go into `Trellis Tools/`, next to `Trellis-Tools`, or the `../<name>` defaults will not find it.

### 6.5 Virtual environments

- Make them inside the repo, after the repo is in its final place.
- Never move or rename a folder that holds one without rebuilding it (section 4).
- If an entry-point script fails with "bad interpreter", the venv was moved. `python -m <tool>` works until you rebuild.

## 7. The helper script

`docs/walkthroughs/scripts/workspace/repo-snapshot.sh`

```
repo-snapshot.sh [--no-path] [ROOT]
```

| Column | Meaning |
| --- | --- |
| name | Folder name |
| branch | Current branch, or `(data)` for a folder that is not a repo |
| HEAD | Full commit hash |
| status lines | Number of lines in `git status --porcelain` (for data: number of files) |
| status SHA-1 | Checksum of that status text, untracked files included |
| stashes | Number of stash entries |
| path | Path relative to ROOT. Left out with `--no-path` |

Properties:

- Read-only. Git runs with `--no-optional-locks`, so not even the index file is refreshed.
- Finds repos one and two levels below ROOT. It works on the flat layout and on the grouped layout, so the same script serves before and after a move.
- Lines are sorted by folder name, so two snapshots compare with `diff`.
- Handles spaces in folder names.
- Runs with the bash that ships with macOS.

Limits:

- The status checksum covers which files are changed, not their content. If a file was already modified before the move and its content changed again, the checksum stays the same. A rename cannot do that, so it is enough for a move. For a stronger check add `git diff | shasum` per repo.
- Two repos with the same folder name in different groups would give two lines with the same name. With `--no-path` you could not tell them apart.
- It does not look deeper than two levels.

Tests run for this document, all read-only:

| Test | Result |
| --- | --- |
| `repo-snapshot.sh .` from the workspace root | 16 lines: 15 repos and `trellis-cam-data` as `(data)`. Exit code 0 |
| `repo-snapshot.sh --no-path /Users/Gardi004/Documents/Trellis-Projects` | Same lines without the path column |
| `repo-snapshot.sh --no-path .` from inside `Trellis Tools/` | 13 repos found one level down (the flat case) |
| `repo-snapshot.sh --help` | Prints the usage text |
| `bash -n repo-snapshot.sh` | No syntax errors |
| Values compared with a hand-written loop (`git rev-parse`, `git status --short`) | Same branch and HEAD for all 15 repos |

It was not tested across a real move, because nothing was moved for this document.
