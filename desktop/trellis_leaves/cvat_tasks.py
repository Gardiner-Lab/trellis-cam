"""Create one CVAT task per batch folder in a local CVAT (Docker), without a password.

    python desktop/trellis_leaves/cvat_tasks.py OUT [--project "Trellis Cam leaves"] [--user admin]

OUT is the dataset folder written by batches.py (or a review package from review.py). Each
<split>/batch_NN folder becomes the task "<prefix> <split> batch_NN" (prefix "leaves" unless
--prefix is given; subset Train or Test) in the project; a task that already exists is
left alone, so the command can be re-run after adding batches. With --drafts it instead adds the
draft outlines of draft.py to every image that has no shapes yet (never touching traced images). The crops are copied into the
cvat_server container and the task is made through CVAT's own API from inside the container, as
the given CVAT user. Needs the `docker` command and a running CVAT.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

CONTAINER = "cvat_server"
STAGE = "/tmp/trellis_leaves"

# Runs inside the container (manage.py shell). Reads its job from STAGE/job.json.
INSIDE = r'''
import json, os, time
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from cvat.apps.engine.models import Project, Task
job = json.load(open("%s/job.json"))
c = APIClient(); c.force_authenticate(get_user_model().objects.get(username=job["user"]))
kw = dict(HTTP_HOST="localhost")
proj = Project.objects.get(name=job["project"])
for t in job["tasks"]:
    if Task.objects.filter(project=proj, name=t["name"]).exists():
        print("exists ", t["name"]); continue
    r = c.post("/api/tasks", {"name": t["name"], "project_id": proj.id, "subset": t["subset"]}, format="json", **kw)
    assert r.status_code == 201, r.content
    tid = r.data["id"]
    files = sorted(os.listdir(t["dir"]))
    data = {"image_quality": 95, "sorting_method": "lexicographical", "use_cache": True}
    data.update({f"client_files[{i}]": open(os.path.join(t["dir"], f), "rb") for i, f in enumerate(files)})
    r = c.post(f"/api/tasks/{tid}/data", data, format="multipart", **kw)
    assert r.status_code == 202, r.content
    for _ in range(600):
        time.sleep(1)
        if Task.objects.get(id=tid).data and Task.objects.get(id=tid).data.size == len(files):
            break
    else:
        raise SystemExit(f"task {tid} did not finish loading its images")
    print("created", t["name"], "| task", tid, "|", len(files), "images")
''' % STAGE


# Runs inside the container: add draft polygons to images that have no shapes yet.
INSIDE_DRAFTS = r'''
import json, os
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from cvat.apps.engine.models import Project, Task
job = json.load(open("%s/job.json"))
drafts = json.load(open("%s/drafts.json"))
c = APIClient(); c.force_authenticate(get_user_model().objects.get(username=job["user"]))
kw = dict(HTTP_HOST="localhost")
proj = Project.objects.get(name=job["project"])
label = proj.label_set.get(name=job["label"]).id
for t in Task.objects.filter(project=proj, name__startswith=job["prefix"] + " ").order_by("id"):
    frames = [os.path.basename(f["name"]) for f in c.get(f"/api/tasks/{t.id}/data/meta", **kw).data["frames"]]
    ann = c.get(f"/api/tasks/{t.id}/annotations", **kw).data
    used = {s["frame"] for s in ann["shapes"]} | {s["frame"] for tr in ann["tracks"] for s in tr["shapes"]}
    shapes = [{"type": "polygon", "frame": i, "label_id": label, "points": d["points"], "occluded": False,
               "outside": False, "z_order": 0, "group": 0, "rotation": 0, "source": "auto", "attributes": []}
              for i, f in enumerate(frames) if i not in used for d in drafts.get(f, [])]
    if shapes:
        r = c.patch(f"/api/tasks/{t.id}/annotations?action=create", {"shapes": shapes, "tags": [], "tracks": []},
                    format="json", **kw)
        assert r.status_code == 200, r.content
    print("drafts ", t.name, "|", len(shapes), "leaves on", len({s["frame"] for s in shapes}), "images |",
          len(used), "images already had shapes and were left alone")
''' % (STAGE, STAGE)


def load_drafts(a):
    drafts = a.out / "drafts.json"
    if not drafts.exists():
        raise SystemExit(f"{drafts} not found: run draft.py first")
    run("docker", "exec", "-u", "root", CONTAINER, "sh", "-c", f"rm -rf {STAGE} && mkdir -p {STAGE}")
    job = a.out / ".cvat_job.json"
    job.write_text(json.dumps({"project": a.project, "user": a.user, "label": "leaf", "prefix": a.prefix}))
    try:
        run("docker", "cp", str(job), f"{CONTAINER}:{STAGE}/job.json")
        run("docker", "cp", str(drafts), f"{CONTAINER}:{STAGE}/drafts.json")
        run("docker", "exec", "-u", "root", CONTAINER, "chmod", "-R", "a+rX", STAGE)
        p = subprocess.run(["docker", "exec", CONTAINER, "python", "manage.py", "shell", "-c", INSIDE_DRAFTS],
                           text=True, capture_output=True)
        print("\n".join(l for l in p.stdout.splitlines() if l.startswith("drafts ")))
        if p.returncode:
            raise SystemExit(p.stderr[-2000:] or p.stdout[-2000:])
    finally:
        job.unlink(missing_ok=True)
        subprocess.run(["docker", "exec", "-u", "root", CONTAINER, "rm", "-rf", STAGE], capture_output=True)


def run(*cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw).stdout


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--project", default="Trellis Cam leaves")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--only", nargs="*", help="batch folders to load, e.g. train/batch_01 (default: all)")
    ap.add_argument("--prefix", default="leaves",
                    help='first word(s) of the task names, e.g. "review 2026-12-16" for a review package')
    ap.add_argument("--drafts", action="store_true",
                    help="add the outlines of OUT/drafts.json (draft.py) to images that have no shapes yet")
    a = ap.parse_args(argv)
    if a.drafts:
        return load_drafts(a)
    batches = sorted(d for d in a.out.glob("*/batch_*") if d.is_dir() and any(d.glob("*.jpg")))
    if a.only:
        batches = [d for d in batches if f"{d.parent.name}/{d.name}" in a.only]
    if not batches:
        raise SystemExit(f"no batch folders with crops under {a.out}")
    run("docker", "exec", "-u", "root", CONTAINER, "sh", "-c", f"rm -rf {STAGE} && mkdir -p {STAGE}")
    tasks = []
    for d in batches:
        split = d.parent.name
        dest = f"{STAGE}/{split}_{d.name}"
        run("docker", "cp", str(d), f"{CONTAINER}:{dest}")
        tasks.append({"name": f"{a.prefix} {split} {d.name}", "subset": split.capitalize(), "dir": dest})
    job = a.out / ".cvat_job.json"
    job.write_text(json.dumps({"project": a.project, "user": a.user, "tasks": tasks}))
    try:
        run("docker", "cp", str(job), f"{CONTAINER}:{STAGE}/job.json")
        run("docker", "exec", "-u", "root", CONTAINER, "chmod", "-R", "a+rX", STAGE)
        p = subprocess.run(["docker", "exec", CONTAINER, "python", "manage.py", "shell", "-c", INSIDE],
                           text=True, capture_output=True)
        print("\n".join(l for l in p.stdout.splitlines() if l.startswith(("created", "exists"))))
        if p.returncode:
            raise SystemExit(p.stderr[-2000:] or p.stdout[-2000:])
    finally:
        job.unlink(missing_ok=True)
        subprocess.run(["docker", "exec", "-u", "root", CONTAINER, "rm", "-rf", STAGE], capture_output=True)


if __name__ == "__main__":
    main()
