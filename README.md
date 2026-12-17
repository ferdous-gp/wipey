# wipey

Find and clear what's filling up your Mac's disk, from the Terminal.

> **Mac only.** wipey works on macOS. It will not run on Windows or Linux.

wipey is one Python file. There is nothing to install besides the file itself, and it never removes anything until you say yes.

## What it cleans

| Group | What it looks for |
|---|---|
| Developer junk | Xcode, Gradle, Android, npm, Yarn, pnpm, pip, Go, Homebrew, VS Code and Cursor caches, old Node versions, `node_modules` in old projects, unused Docker / OrbStack data |
| AI models | Ollama, Hugging Face, LM Studio and other local models |
| Caches & logs | App caches, logs, iOS backups, Mail attachment downloads |
| Installers & leftovers | Old `.dmg`, `.pkg`, `.xip`, `.iso` files and files left by apps you removed |
| Large files | Big files in your home folder |
| Duplicates | Identical files in Desktop, Documents, Downloads, Pictures, Movies, Music |
| Trash | Empties the Trash |

## Requirements

- A Mac
- Python 3. Check with `python3 --version`. If it's missing, run `xcode-select --install`.

## Install

Copy and paste this into Terminal:

```bash
git clone https://github.com/ferdous-gp/wipey.git ~/.wipey
echo 'alias wipey="python3 ~/.wipey/wipey.py"' >> ~/.zshrc
source ~/.zshrc
```

## Run

Start with a report. This changes nothing:

```bash
wipey scan
```

Then clean, one group at a time:

```bash
wipey
```

## Commands

| Command | What it does |
|---|---|
| `wipey` | Scan everything, then clean group by group (asks first) |
| `wipey scan` | Report only, change nothing |
| `wipey status` | Free space in one line |
| `wipey lens [path]` | Biggest folders inside a path (default: your home folder) |
| `wipey dev` | Developer junk only |
| `wipey ai` | AI models only |
| `wipey caches` | Caches and logs only |
| `wipey installers` | Installers and leftovers only |
| `wipey large --min 500` | Files over 500 MB in your home folder |
| `wipey dupes` | Identical files |
| `wipey trash` | Empty the Trash |

Add `--dry-run` to any command to see what would happen without changing anything.

## How cleaning works

1. wipey lists what it found, numbered, with sizes. Items that are safe to rebuild are marked `*`.
2. You choose:
   - **Enter** cleans the marked items
   - **a** cleans all
   - numbers like `1,3-5` clean just those
   - **s** skips the group, **q** quits
3. wipey shows a summary and waits for **y**.

What happens to the files:

- **Caches** (things your tools rebuild or download again) are deleted for good, so the space comes back right away.
- **Your own files** (installers, large files, duplicates, iOS backups, app leftovers) go to the Trash. Run `wipey trash` to empty it and get the space back.
- **Ollama models** are removed with `ollama rm`. **Docker / OrbStack** data is removed with `docker system prune -f`. wipey shows the command before it runs.

## First run

macOS will ask for a few permissions. Allow them:

- Terminal access to Downloads, Desktop and Documents
- Terminal control of Finder (used to move files to the Trash)

If wipey says some folders were off-limits, give your terminal app Full Disk Access: **System Settings › Privacy & Security › Full Disk Access**.

## Update

```bash
git -C ~/.wipey pull
```

## Uninstall

Move `~/.wipey` to the Trash and remove the `alias wipey=...` line from `~/.zshrc`.

## A note of care

wipey deletes files. Read each list before you press **y**, and try `--dry-run` first if you're unsure.
