"""Bring your own model: run models people trained themselves (ONNX) on Trellis Cam pictures.

A model is a folder with ``model.onnx`` and ``model.json`` (and, best, ``sample.jpg``); see
docs/BRING_YOUR_OWN_MODEL.md. Modules:

    onnxfile   read an ONNX file's inputs, outputs and operators without running it; safety checks
    schema     model.json: fields, defaults, checks in plain sentences
    readers    picture -> model input; model outputs -> one common Result
    runtime    a checked model folder, run with onnxruntime on the CPU
    registry   the models added to the app (the API for add-ons)
    analysis   run a model on a library entry and write results.json / results.csv / instances.csv
    scale      mm per pixel of a picture (the entry's Review-tab scale, or an add-on's provider)
    archive    unpack a model folder sent as a .zip, safely
    web        the "My models" page and the dataset tab's API
    cli        python -m trellis_byom check | init | run
"""
__version__ = "0.1.0"
