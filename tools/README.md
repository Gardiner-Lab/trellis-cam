# tools

## repo_sync.sh: push a snapshot to GitHub

The project lives in the **private** repository `Gardiner-Lab/trellis-cam`.

- **`main`** is the stable line. Only you merge into it, from `dev`, when you want: open a pull request `dev → main` on GitHub, or run `git switch main && git merge dev && git push`.
- **`dev`** is where routine and agent updates go. Never commit to `main` directly.

Run this from Git Bash on the `dev` branch:

```bash
bash tools/repo_sync.sh "Short description of what changed"
```

The script runs these steps in order:

1. **Refuses** to run on `main`/`master`, or on a detached HEAD.
2. **Refuses** to commit if `git user.email` isn't a `…@users.noreply.github.com` address. This keeps personal email out of the commit history. Set it once with `git config --local user.email "<id>+<login>@users.noreply.github.com"`.
3. **Size check:** warns about files over 50 MB and stops on files over 100 MB (GitHub's limit).
4. **Secret scan** of every new or changed file:
   - It **stops** on:
     - real token formats (`hf_…`, `ghp_…`, `sk-…`, AWS keys)
     - private-key blocks
     - the owner's institutional email domain
     - `.env` / `ble.conf` / key files
     - real-looking `psk=` / `password=` / `pin=` assignments
   - Absolute personal paths (`C:\Users\<name>\…`) are listed as cleanup notes but don't block.
   - `tests/` is skipped, because it uses obviously fake secrets on purpose.
5. **Tests:** runs `.venv` `unittest discover`. A failure doesn't block the commit. The message is prefixed `WIP:` and the test result line goes in the message body.
6. `git add -A`, commits with the `Co-Authored-By: Claude …` trailer, and pushes the current branch.

**Idempotent:** with no changes it prints "nothing to commit" and exits 0. It still pushes any commits that haven't been pushed yet.

**Not in the repo:**
- Big or regenerable files are listed in `.gitignore`: venvs, caches, `docs/assembly_video/{cache,frames}`, `*.mp4`, `*.dng`, `trellis-data/`, `_analysis/`, G-code, model weights, FEA meshes.
- The assembly video (`docs/assembly_video/trellis_cam_assembly.mp4`) belongs in a GitHub Release, not in git:
  ```bash
  gh release create v0.1 docs/assembly_video/trellis_cam_assembly.mp4 --repo Gardiner-Lab/trellis-cam
  ```
