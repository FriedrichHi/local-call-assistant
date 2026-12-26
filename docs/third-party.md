# Licences of what it downloads

This repository contains only its own code, under the [MIT licence](../LICENSE). Installing it
downloads libraries, and using it downloads two models. Each has its own licence. Checked on
26 December 2026 against the installed packages, PyPI and the model pages; it is not legal
advice.

## Models

| Model | For | Licence |
|---|---|---|
| Whisper, converted by [Systran](https://huggingface.co/Systran/faster-whisper-small) (`small`, `large-v3` and others) | transcription | the converted models say MIT; [OpenAI's originals](https://huggingface.co/openai/whisper-small) on Hugging Face say Apache-2.0 |
| [bert-base-multilingual-cased-ner-hrl](https://huggingface.co/Davlan/bert-base-multilingual-cased-ner-hrl) by Davlan | finding names before a summary | AFL-3.0. The file used is a [conversion by Xenova](https://huggingface.co/Xenova/bert-base-multilingual-cased-ner-hrl), whose page names no licence of its own |

They are downloaded from Hugging Face to your computer and are not part of this repository.

## Libraries it asks for

| Library | For | Licence |
|---|---|---|
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), with CTranslate2 | transcription | MIT |
| [PyAV](https://github.com/PyAV-Org/PyAV) | reading audio files | BSD-3-Clause. Its ready-made packages contain FFmpeg (which reports LGPL 3 or later) and the video encoders x264 and x265, whose own licence is the GPL |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | running the name model | MIT |
| [tokenizers](https://github.com/huggingface/tokenizers), [huggingface-hub](https://github.com/huggingface/huggingface_hub) | the name model and downloads | Apache-2.0 |
| [NumPy](https://github.com/numpy/numpy) | audio and numbers | BSD-3-Clause and others |
| [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) | recording on Windows | Apache-2.0 |
| [nvidia-cublas-cu12](https://pypi.org/project/nvidia-cublas-cu12/) | graphics card on Windows, only with the `gpu` extra | NVIDIA's own, **not open source** |

These bring more libraries along, all under permissive licences or the MPL-2.0 (tqdm).

If you only use the program, there is nothing to do. If you pass on a bundle that contains these
files, such as an installer, read the licences of PyAV's FFmpeg, x264 and x265 and of the NVIDIA library first.
