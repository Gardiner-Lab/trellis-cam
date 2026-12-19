# PyInstaller spec for the Trellis Cam desktop app.  Build from desktop/:
#
#     pyinstaller --noconfirm packaging/trellis_cam.spec
#
# Result: dist/Trellis Cam.app (macOS) or dist/Trellis Cam/ (Windows, Linux).
#
# PUBLIC BUILD BY DEFAULT.  Only the packages of this repository go in. Add-ons (for example the
# private analysis models) are packed in only when the person building asks for them by name:
#
#     TRELLIS_BUILD_ADDONS=module_a,module_b          add-on modules to pack in and load
#     TRELLIS_BUILD_ADDON_PATHS=/path/one:/path/two   folders they are imported from (os.pathsep)
#     TRELLIS_BUILD_ADDON_DATA=/dir=name;/dir2=name2  extra folders to pack in as <app>/<name>
#
# A build made with these is NOT for publication: its name gets the suffix in TRELLIS_BUILD_SUFFIX
# (default " (lab)"), and packaging/check_public.py refuses to pass it.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

DESKTOP = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(DESKTOP))
from trellis_app import __version__  # noqa: E402

addons = [a.strip() for a in os.environ.get("TRELLIS_BUILD_ADDONS", "").split(",") if a.strip()]
addon_paths = [p for p in os.environ.get("TRELLIS_BUILD_ADDON_PATHS", "").split(os.pathsep) if p]
addon_data = [tuple(x.split("=", 1)) for x in os.environ.get("TRELLIS_BUILD_ADDON_DATA", "").split(";") if "=" in x]
NAME = "Trellis Cam" + (os.environ.get("TRELLIS_BUILD_SUFFIX", " (lab)") if addons else "")
sys.path[:0] = addon_paths

own = ["trellis_app", "trellis_dashboard", "trellis_render", "trellis_calib", "trellis_byom"]
hidden, datas = [], []
for pkg in own + addons:
    hidden += collect_submodules(pkg)
    datas += collect_data_files(pkg, excludes=["**/__pycache__/*", "**/*.patch", "**/*.md"])
datas += collect_data_files("imageio_ffmpeg")           # the ffmpeg program the renderer runs
# My models (trellis_byom) runs people's own ONNX models with onnxruntime: its Python part and its
# libraries (pyinstaller-hooks-contrib's hook collects the libraries). Its test models
# (onnxruntime/datasets/*.onnx) and its developer tools are left out: no model file is ever packed.
hidden += ["onnxruntime", "onnxruntime.capi._pybind_state"]
ORT_EXCLUDES = ["onnxruntime.tools", "onnxruntime.transformers", "onnxruntime.quantization", "onnxruntime.datasets",
                "onnxruntime.backend", "onnxruntime.training"]
datas += [(src, dest) for src, dest in addon_data]

# The list of add-ons packed in travels as a start-up hook, so the source tree is never written to.
build_dir = Path(SPECPATH).resolve() / "_build"
build_dir.mkdir(exist_ok=True)
hook = build_dir / "bundled_addons_hook.py"
hook.write_text("import os\nos.environ.setdefault('TRELLIS_BUNDLED_ADDONS', %r)\n" % ",".join(addons), encoding="utf-8")
(build_dir / "BUILD_INFO.txt").write_text(
    f"name={NAME}\nversion={__version__}\naddons={','.join(addons)}\n", encoding="utf-8")
datas += [(str(build_dir / "BUILD_INFO.txt"), ".")]

ICONS = Path(SPECPATH) / "icon"                          # made by icon/make_icon.py
ICON = str(ICONS / {"darwin": "trellis-cam.icns", "win32": "trellis-cam.ico"}.get(sys.platform, "trellis-cam.png"))
datas += [(str(ICONS / "trellis-cam.png"), "icon")]      # the window's icon on Linux

a = Analysis([str(Path(SPECPATH) / "trellis_cam_app.py")], pathex=[str(DESKTOP)] + addon_paths, datas=datas,
             hiddenimports=hidden, runtime_hooks=[str(hook)],
             excludes=["tkinter", "matplotlib", "IPython", "pytest"] + ORT_EXCLUDES, noarchive=False)
# onnxruntime's own test models are dropped; a lab build's models come only through TRELLIS_BUILD_ADDON_DATA
# (never in a public build, which check_public.py checks), so those are kept.
a.datas = [d for d in a.datas if not (d[0].lower().endswith(".onnx") and d[0].replace("\\", "/").startswith("onnxruntime/"))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=False, upx=False,
          target_arch=None, icon=None if sys.platform.startswith("linux") else ICON)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name=NAME + ".app", icon=ICON, bundle_identifier="nl.gardinerlab.trelliscam", version=__version__,
                 info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": __version__,
                             "CFBundleDisplayName": NAME})
