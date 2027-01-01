# Third-party licences

The project's own code is under the [MIT licence](../LICENSE). The speaker
engine includes a port under Apache-2.0. Libraries and models each have their
own licence. The original list was checked on
26 December 2026 against the installed packages, PyPI and the model pages; it is not legal
advice.

## Speaker engine

[`speakers.py`](../src/local_call_assistant/speakers.py) adapts the windowing,
speaker cache, frame selection and inference logic from
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/tree/master/sherpa-onnx/csrc)
(`nemotron-diarization.cc`, `nemotron-diarization-model.cc` and their headers).
Copyright (c) 2026 Xiaomi Corporation and Pingfeng Luo.
The [Apache License 2.0](../src/local_call_assistant/licenses/sherpa-onnx-LICENSE.txt)
applies to the port. The Python version uses NumPy, supports only the 30.4 second
profile and numbers speakers in order of first speech.

The engine takes a local ONNX export of
[NVIDIA Nemotron 3 Diarization](https://huggingface.co/nvidia/Nemotron-3-Diarization)
(OpenMDW-1.1). Settings offers the separate
[sherpa-onnx int8 export](https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-nemotron-3-diarization-int8-2026-12-21.tar.bz2)
from GitHub. Only **Download** fetches it. The app checks the archive and
the single ONNX file against the sizes and SHA-256 hashes in
[`speaker_model.py`](../src/local_call_assistant/speaker_model.py).

## Page window

The Windows installer includes the x64 loader, Core and WinForms assemblies
from Microsoft.Web.WebView2 **1.0.4443.33**. The source launcher gets them
from NuGet. Microsoft's [BSD-style licence](../launcher/windows/WebView2-LICENSE.txt)
and [notices](../launcher/windows/WebView2-NOTICE.txt) travel with them.
The Evergreen WebView2 Runtime is a shared Microsoft installation with its
own terms. We do not redistribute the runtime.

Only the window helper needs pythonnet 3.2.1, clr_loader 0.3.1, cffi 2.0.0
and pycparser 2.23 (MIT or BSD-style licences, see the wheel notices).
The build and source setup use the same `requirements-window.txt` with
wheel-only, hash-checked installation. The Windows host uses the WinForms
control directly. It does not need pywebview, Bottle, proxy_tools or
typing_extensions for the window. In particular, no Windows setup builds the
source-only proxy_tools package. The speech packages have separate dependencies.

The optional Linux development extra uses pywebview 6.2.1 (BSD), which
imports Bottle, proxy_tools and typing_extensions. It uses the system GTK
and WebKitGTK bindings. The test environment may need a locally prepared
proxy_tools wheel. No Bottle server runs.

## Models

| Model | For | Licence |
|---|---|---|
| Whisper, converted by [Systran](https://huggingface.co/Systran/faster-whisper-small) (`small`, `large-v3` and others) | transcription | the converted models say MIT; [OpenAI's originals](https://huggingface.co/openai/whisper-small) on Hugging Face say Apache-2.0 |
| [bert-base-multilingual-cased-ner-hrl](https://huggingface.co/Davlan/bert-base-multilingual-cased-ner-hrl) by Davlan | finding names before a summary | AFL-3.0. The file used is a [conversion by Xenova](https://huggingface.co/Xenova/bert-base-multilingual-cased-ner-hrl), whose page names no licence of its own |

They are downloaded from Hugging Face to your computer and are not part of this repository.

## Libraries it asks for

| Library | For | Licence |
|---|---|---|
| [pypdf](https://github.com/py-pdf/pypdf) 7.4.2 | PDF text for call packages, included in Windows setup and optional with the `documents` extra | BSD-3-Clause |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), with CTranslate2 | transcription | MIT |
| [PyAV](https://github.com/PyAV-Org/PyAV) | reading audio files | BSD-3-Clause for its own code. The ready-made Linux package of version 18.1.1 contains FFmpeg with the video encoders x264 and x265, which are under the GPL |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | running the name and speaker models | MIT |
| [tokenizers](https://github.com/huggingface/tokenizers), [huggingface-hub](https://github.com/huggingface/huggingface_hub) | the name model and downloads | Apache-2.0 |
| [NumPy](https://github.com/numpy/numpy) | audio and numbers | BSD-3-Clause and others |
| [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) | recording on Windows | Apache-2.0 |
| [nvidia-cublas-cu12](https://pypi.org/project/nvidia-cublas-cu12/) | graphics card on Windows, only with the `gpu` extra | NVIDIA's own, **not open source** |

These bring more libraries along. Checked was what each Linux package says about its own code
(Python 3.14; faster-whisper 1.2.1, CTranslate2 4.9.5, PyAV 18.1.1, ONNX Runtime 1.32.0,
tokenizers 0.23.3, huggingface-hub 2.8.0, NumPy 2.5.5). Ready-made packages can contain further system libraries with their own terms, for
example the GCC runtime; these were not all looked through.

If you want to pass on a bundle with these files, such as an installer, go through the licences of
everything in it first, above all FFmpeg, x264, x265 and the NVIDIA library.
