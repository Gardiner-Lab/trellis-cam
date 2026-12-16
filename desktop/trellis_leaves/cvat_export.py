"""Export the finished leaf tasks from the local CVAT into one folder that train.py reads.

    python desktop/trellis_leaves/cvat_export.py EXPORT [--project "Trellis Cam leaves"] [--all]

Only tasks whose job is marked "completed" in CVAT are exported (the others still hold uncorrected
SAM drafts); --all takes every task. Each task is exported as "COCO 1.0" with images through
CVAT's own API from inside the cvat_server container, then merged by subset into
    EXPORT/annotations/instances_Train.json, instances_Test.json and EXPORT/images/<Subset>/...
EXPORT is rebuilt from scratch on every run.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

CONTAINER = "cvat_server"
STAGE = "/tmp/trellis_leaves_export"

INSIDE = r'''
import json, os, time
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from cvat.apps.engine.models import Project, Task, Job
job = json.load(open("%s/job.json"))
c = APIClient(); c.force_authenticate(get_user_model().objects.get(username=job["user"]))
kw = dict(HTTP_HOST="localhost")
out = []
for t in Task.objects.filter(project__name=job["project"]).order_by("id"):
    states = {j.state for j in Job.objects.filter(segment__task=t)}
    if not job["all"] and states != {"completed"}:
        print("skipped", t.name, "|", ",".join(sorted(states))); continue
    r = c.post(f"/api/tasks/{t.id}/dataset/export?format=COCO%%201.0&save_images=true", **kw)
    assert r.status_code == 202, r.content
    for _ in range(600):
        s = c.get("/api/requests/" + r.data["rq_id"], **kw).data
        if s["status"] in ("finished", "failed"): break
        time.sleep(1)
    assert s["status"] == "finished", s
    d = c.get(s["result_url"].split("localhost", 1)[1], **kw)
    assert d.status_code == 200, d.status_code
    path = "%s/task_%%d.zip" %% t.id
    # CVAT hands the file to its web server (X-Accel-Redirect: /data/... = /home/django/data/...)
    src = "/home/django" + d["X-Accel-Redirect"]
    with open(src, "rb") as fi, open(path, "wb") as fh: fh.write(fi.read())
    out.append({"id": t.id, "name": t.name, "subset": t.subset, "zip": path})
    print("exported", t.name)
json.dump(out, open("%s/done.json", "w"))
''' % (STAGE, STAGE, STAGE)


def sh(*cmd):
    return subprocess.run(cmd, check=True, text=True, capture_output=True).stdout


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", type=Path)
    ap.add_argument("--project", default="Trellis Cam leaves")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--all", action="store_true", help="also export tasks not marked completed")
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "job.json").write_text(json.dumps({"project": a.project, "user": a.user, "all": a.all}))
        sh("docker", "exec", "-u", "root", CONTAINER, "sh", "-c", f"rm -rf {STAGE} && mkdir -p {STAGE} && chmod 777 {STAGE}")
        try:
            sh("docker", "cp", str(tmp / "job.json"), f"{CONTAINER}:{STAGE}/job.json")
            p = subprocess.run(["docker", "exec", CONTAINER, "python", "manage.py", "shell", "-c", INSIDE],
                               text=True, capture_output=True)
            print("\n".join(l for l in p.stdout.splitlines() if l.startswith(("exported", "skipped"))))
            if p.returncode:
                raise SystemExit(p.stderr[-2000:] or p.stdout[-2000:])
            sh("docker", "cp", f"{CONTAINER}:{STAGE}/.", str(tmp / "got"))
        finally:
            subprocess.run(["docker", "exec", "-u", "root", CONTAINER, "rm", "-rf", STAGE], capture_output=True)
        tasks = json.loads((tmp / "got" / "done.json").read_text())
        if not tasks:
            raise SystemExit("no completed task to export (mark the job as completed in CVAT, or use --all)")
        if a.export.exists():
            shutil.rmtree(a.export)
        (a.export / "annotations").mkdir(parents=True)
        merged = {}
        for t in tasks:
            d = tmp / f"x{t['id']}"
            zipfile.ZipFile(tmp / "got" / Path(t["zip"]).name).extractall(d)
            sub = t["subset"] or "Train"
            m = merged.setdefault(sub, {"images": [], "annotations": [], "categories": None})
            for f in sorted((d / "annotations").glob("instances_*.json")):
                coco = json.loads(f.read_text())
                m["categories"] = m["categories"] or coco["categories"]
                files = {p.name: p for p in (d / "images").rglob("*") if p.is_file()}
                ids = {}
                for im in coco["images"]:
                    name = Path(im["file_name"]).name
                    ids[im["id"]] = len(m["images"]) + 1
                    (a.export / "images" / sub).mkdir(parents=True, exist_ok=True)
                    shutil.copy(files[name], a.export / "images" / sub / name)
                    m["images"].append(dict(im, id=ids[im["id"]], file_name=name))
                for an in coco["annotations"]:
                    m["annotations"].append(dict(an, id=len(m["annotations"]) + 1, image_id=ids[an["image_id"]]))
        for sub, m in merged.items():
            (a.export / "annotations" / f"instances_{sub}.json").write_text(json.dumps(m))
            print(f"{sub}: {len(m['images'])} images, {len(m['annotations'])} leaves")


if __name__ == "__main__":
    main()
