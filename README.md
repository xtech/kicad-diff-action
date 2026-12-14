# KiCad Diff Action

Review PCB, schematic and BOM changes in a standalone HTML viewer. Switch between
overlay and side-by-side views, toggle copper fills, and step through highlighted
changes. Open **2D renders** to pan and zoom the proposed board's **Top** and
**Bottom** sides in full color, even when no layers changed. PcbDraw uses the
outline on `Edge.Cuts` to shape these views. The viewer works offline once
downloaded.

## Generate a diff

Use a Linux runner with Git and Docker. Set the repository variable
`KICAD_BOARD` to the repository-relative path shared by the PCB and root
schematic, without `.kicad_pcb` or `.kicad_sch`. You can also set `board`
directly in the workflow. Both files must exist at that path in both revisions.

```yaml
name: KiCad diff
on: pull_request
permissions:
  contents: read

jobs:
  diff:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 2
          persist-credentials: false
      - uses: xtech/kicad-diff-action@main
        with:
          board: ${{ vars.KICAD_BOARD }}
```

The action compares the PR base against the checked-out merge commit. For
other events, set `base` to a fetched Git revision and adjust `fetch-depth`.
Use `@main` to follow updates or pin both actions to a reviewed commit SHA.

The job summary links to two artifacts in the repository running the workflow.
Run the action once per workflow run because the artifact names are fixed.

| Output | Artifact | Contents |
| --- | --- | --- |
| `preview-url` | `pcb-diff.html` | Interactive viewer with embedded plots and BOM changes |
| `diff-url` | `kibot-diffs` | ZIP with PDFs, SVGs (including `renders/top.svg` and `renders/bottom.svg`), thumbnails, BOMs and their text diff |

Artifacts contain design data. Choose the visibility of the consuming repository
and access to its workflow runs accordingly. Rendering uses temporary Git snapshots
and runs in a KiCad 10 container with networking disabled.

## Render local changes

Copy only [run-kibot-diff.sh](run-kibot-diff.sh) into the board repository.
On Linux with Bash, Git, tar, rsync and Docker, run it from the repository root.

```bash
bash run-kibot-diff.sh         # Compare with local main
bash run-kibot-diff.sh HEAD    # Review uncommitted changes
```

Open `local-diff/pcb-diff.html`. The plots and BOM files are in the same directory.
The comparison includes staged, unstaged and non-ignored untracked files. Pass
any local Git revision as the base. If `main` is missing, the default falls
back to `origin/HEAD`, then `HEAD`.

The script looks for a PCB and schematic with the same path, preferring a
unique match with a `.kicad_pro` file. To select a board, set `KICAD_BOARD`
in your shell. For a custom BOM, set `BOM_CONFIG` and `BOM_FILE` to the
workflow's `bom-config` and `bom-file` values.

```bash
KICAD_BOARD=hardware/controller bash run-kibot-diff.sh origin/main
```

Each run fetches the latest commit on this action's `main` branch from GitHub
and prints its short SHA. Copies of the script with an old SHA pin need a
one-time replacement. For offline use, set `KICAD_DIFF_ACTION_REPO` to a local
clone. The script uses that clone's `main` branch and requires the Docker image
`ghcr.io/inti-cmnb/kicad10_auto_full:latest` to be available locally.

## Bill of materials

Open **BOM diff** to filter by added, changed or removed parts. Each designator
shows the before and after values for the fields that changed. Search by
designator, field name or value. The ZIP also includes both normalized CSVs
and `bom_diff.txt`.

By default, KiCad exports designators, values, footprints and DNP status.
To compare production BOMs, set both optional inputs under `with`.

- `bom-config` gives the path to a KiBot configuration relative to the repository root.
- `bom-file` gives the CSV path relative to KiBot's output directory. The CSV must
  have a `Designator` column with comma-separated references.

Both revisions use the proposed revision's `bom` target with the
`drc` and `set_text_variables` preflights skipped.

## Optional pull request comment

Put this separate workflow on the default branch. Match `workflows` to the
generating workflow's name. Only this job needs permission to write comments.
It reads the completed run's artifact as data and updates one comment per PR
with the artifact links and a BOM summary. It also links `kibot-outputs` if present.

```yaml
name: Post KiCad diff
on:
  workflow_run:
    workflows: [KiCad diff]
    types: [completed]
permissions:
  actions: read
  contents: read
  pull-requests: write

jobs:
  comment:
    if: github.event.workflow_run.event == 'pull_request' && github.event.workflow_run.conclusion == 'success'
    runs-on: ubuntu-latest
    steps:
      - uses: xtech/kicad-diff-action/comment@main
```

## Develop the viewer

Keep the action and board in separate checkouts. From the board checkout, run
`bash /path/to/kicad-diff-action/run.sh "$KICAD_BOARD" HEAD^` with
`KICAD_BOARD` set in your shell. Set `BOM_CONFIG` and `BOM_FILE` for a custom BOM.
The script compares committed snapshots and prints the temporary preview path.

Edit `diff-gallery.html` in the action checkout. To refresh the HTML without
running KiCad again, change to the preview directory containing `diff/` and run
`python3 /path/to/kicad-diff-action/render-diff.py > pcb-diff.html`.
Keep all design inputs and generated outputs outside this repository.
