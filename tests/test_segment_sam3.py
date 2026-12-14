"""Optional end-to-end test of the SAM 3 / SAM 3.1 backend.

Skipped unless the separate ``.venv-sam`` environment exists AND SAM weights are already in the
Hugging Face cache (facebook/sam3.1 or facebook/sam3; both are gated, see
desktop/trellis_segment/README.md). The test itself runs in the main venv and never imports torch:
it shells out to ``.venv-sam`` to segment rendered synthetic seedling-tray frames.

    .venv/Scripts/python -m unittest tests.test_segment_sam3
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402

SAM_PY = next((p for p in (ROOT / ".venv-sam" / "Scripts" / "python.exe", ROOT / ".venv-sam" / "bin" / "python")
               if p.is_file()), None)


def hf_cache_dir() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    return home / "hub"


def cached_weights():
    hub = hf_cache_dir()
    for repo, fname in (("models--facebook--sam3.1", "sam3.1_multiplex.pt"), ("models--facebook--sam3", "sam3.pt")):
        hits = list((hub / repo / "snapshots").glob(f"*/{fname}")) if (hub / repo).is_dir() else []
        if hits:
            return hits[0]
    return None


WEIGHTS = cached_weights()


@unittest.skipUnless(SAM_PY is not None, ".venv-sam not found (optional SAM 3 environment)")
@unittest.skipUnless(WEIGHTS is not None, "SAM 3 / 3.1 weights not in the Hugging Face cache (gated download)")
class Sam3BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_sam3_"))
        cls.ds = cls.tmp / "tray"
        # 4 frames, 1600x1200 (rendered seedlings: two cotyledons each, on soil in a dark tray)
        cls.truth = make_synthetic.generate_tray(cls.ds, 4, (1600, 1200), interval_min=720)
        make_synthetic.write_tray_layout(cls.ds, cls.truth)
        env = dict(os.environ, PYTHONPATH=str(ROOT / "desktop"), PYTHONUNBUFFERED="1")
        cls.proc = subprocess.run([str(SAM_PY), "-m", "trellis_segment", str(cls.ds), "--backend", "sam3",
                                   "--prompts", "seedling,plant", "--overlays", "1"],
                                  capture_output=True, text=True, env=env, timeout=1800)
        cls.out = cls.ds / "_analysis" / "segment"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_runs_and_finds_seedlings(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout[-3000:] + self.proc.stderr[-3000:])
        run = json.loads((self.out / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["model"]["backend"], "sam3")
        self.assertIn(run["model"]["model"], ("sam3", "sam3.1"))
        with open(self.out / "plants.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        last_ts = max(r["timestamp_utc"] for r in rows)
        found = {r["cell"] for r in rows if r["timestamp_utc"] == last_ts}
        truth = set(self.truth["frames"][-1]["plants"])
        self.assertGreaterEqual(len(found & truth), int(0.7 * len(truth)), (found, truth))
        self.assertLessEqual(len(found - truth), 1, found - truth)  # at most one false cell
