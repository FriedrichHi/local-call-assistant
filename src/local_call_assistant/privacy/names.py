"""Finds people's names with a small language model on this computer.

The model is a multilingual BERT trained to recognise names (German, English,
Portuguese and seven other languages). It runs with the same libraries that
transcription already needs, and is downloaded once from Hugging Face.

A model that silently finds nothing would let every name through. That is not
theory: the smallest file of this very model does so on some processors. So the file
is pinned by its checksum, and before every use the model has to find the names in
known sentences. If it does not, nothing may be sent.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path
from typing import Any

from local_call_assistant.privacy.deidentify import DeidentifyError, with_capitals

REPOSITORY = "Xenova/bert-base-multilingual-cased-ner-hrl"  # weights by Davlan, AFL-3.0
REVISION = "263e82c06569c8c2ac46238a7ae5107598934234"
FILES = {
    "onnx/model_fp16.onnx": "6be21f6a84c9fad33dd4c13261531564695a60df9333aa28c4cc379d82739540",
    "tokenizer.json": "bf1b59b7b11c95f194f51708d918eea378e09d05f84c0e1656dc5180e8117088",
    "config.json": "7aa891abae067f95a40f5e2005b3de44824a083f256802934a993d301ec25076",
}
# Low on purpose: rather replace a word too many than send a name.
PERSON_PROBABILITY = 0.15
MAX_TOKENS = 448  # the model takes 512
LINES_PER_WINDOW = 12  # neighbouring lines help to recognise a name
SELF_TEST = (("Guten Morgen, hier ist Anna Müller von der Firma Solarwerk.", "Anna Müller"),
             ("Mr. Okonkwo will call you back on Thursday.", "Okonkwo"),
             ("O senhor João Figueiredo mora em Lisboa.", "João Figueiredo"))


class LocalNameFinder:
    """Call it with lines of text; see deidentify.NameFinder."""

    def __init__(self, *, local_only: bool = False) -> None:
        # Missing files take precedence over a missing inference library for live help.
        files = _files(True) if local_only else None
        try:
            import numpy
            import onnxruntime
            from tokenizers import Tokenizer
        except ImportError as error:
            raise DeidentifyError("the part that removes names is not installed; run: "
                                  'pip install -e ".[summaries]"') from error
        self._numpy = numpy
        if files is None:
            files = _files(False)
        self._tokenizer = Tokenizer.from_file(str(files["tokenizer.json"]))
        labels = json.loads(files["config.json"].read_text(encoding="utf-8"))["id2label"]
        self._begins = next(int(i) for i, label in labels.items() if label == "B-PER")
        self._continues = next(int(i) for i, label in labels.items() if label == "I-PER")
        self._model: Any = onnxruntime.InferenceSession(
            str(files["onnx/model_fp16.onnx"]), providers=["CPUExecutionProvider"])
        self._self_test()

    def _self_test(self) -> None:
        for sentence, name in SELF_TEST:
            if name not in [sentence[a:b] for a, b in self._in_text(sentence)]:
                raise DeidentifyError("the part that finds names does not work on this computer")

    def __call__(self, lines: list[str]) -> list[list[tuple[int, int]]]:
        result: list[list[tuple[int, int]]] = []
        for window in self._windows(lines):
            text, starts = "", []
            for line in window:
                starts.append(len(text))
                text += line + "\n"
            spans = self._in_text(text)
            for line, start in zip(window, starts, strict=True):
                result.append([(a - start, b - start) for a, b in spans
                               if start <= a and b <= start + len(line)])
        return result

    def _windows(self, lines: list[str]) -> list[list[str]]:
        windows: list[list[str]] = []
        size = 0
        for line in lines:
            tokens = len(self._tokenizer.encode(line).ids)
            if not windows or size + tokens > MAX_TOKENS or len(windows[-1]) == LINES_PER_WINDOW:
                windows.append([])
                size = 0
            windows[-1].append(line)
            size += tokens
        return windows

    def _in_text(self, text: str) -> list[tuple[int, int]]:
        """Names in one window. A single very long line is read in overlapping parts."""
        encoding = self._tokenizer.encode(with_capitals(text), add_special_tokens=False)
        begin, end = (self._tokenizer.token_to_id(t) for t in ("[CLS]", "[SEP]"))
        spans: list[tuple[int, int]] = []
        step = MAX_TOKENS - 64
        for at in range(0, max(1, len(encoding.ids)), step):
            ids = encoding.ids[at:at + MAX_TOKENS]
            scores = self._person_scores([begin, *ids, end])[1:-1]
            for (a, b), (begins, continues) in zip(encoding.offsets[at:at + MAX_TOKENS], scores,
                                                   strict=True):
                if begins + continues >= PERSON_PROBABILITY and b > a:
                    spans.append((a, b))
            if at + MAX_TOKENS >= len(encoding.ids):
                break
        return _whole_names(text, sorted(set(spans)))

    def _person_scores(self, ids: list[int]) -> Any:
        np = self._numpy
        inputs = {"input_ids": np.array([ids], np.int64),
                  "attention_mask": np.ones((1, len(ids)), np.int64),
                  "token_type_ids": np.zeros((1, len(ids)), np.int64)}
        raw = self._model.run(None, inputs)[0][0].astype(np.float64)
        odds = np.exp(raw - raw.max(axis=1, keepdims=True))
        return (odds / odds.sum(axis=1, keepdims=True))[:, [self._begins, self._continues]]


def _whole_names(text: str, pieces: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Join word pieces to words, and the words of one name to a name."""
    def in_word(i: int) -> bool:
        return 0 <= i < len(text) and (text[i].isalnum() or text[i] in "'’-")

    names: list[tuple[int, int]] = []
    for start, end in pieces:
        if not any(c.isalnum() for c in text[start:end]):
            continue  # a full stop would join "Anna Weber. Schönen Tag" into one name
        while in_word(start - 1):
            start -= 1
        while in_word(end):
            end += 1
        if names and start < names[-1][1]:  # another piece of the same word
            names[-1] = (names[-1][0], max(end, names[-1][1]))
        elif names and text[names[-1][1]:start] == " ":
            names[-1] = (names[-1][0], end)
        else:
            names.append((start, end))
    # "Rachel Adeyemi's report": the ending is not part of the name.
    return [(a, b - 2 if text[a:b].lower().endswith(("'s", "’s")) else b) for a, b in names]


class MissingModel(DeidentifyError):
    """No complete, verified local copy."""


def _files(local_only: bool) -> dict[str, Path]:
    return {name: _fetch(name, checksum, local_only=local_only)
            for name, checksum in FILES.items()}


def model_is_here() -> bool:
    try:
        _files(True)
    except MissingModel:
        return False
    return True


def _fetch(name: str, checksum: str, *, local_only: bool = False, force: bool = False,
           progress: type | None = None) -> Path:
    if local_only:
        try:
            from huggingface_hub import try_to_load_from_cache

            found = try_to_load_from_cache(REPOSITORY, name, revision=REVISION)
            if isinstance(found, str):
                return _checked(Path(found), checksum)
        except Exception as error:
            raise MissingModel("the name model is missing or damaged") from error
        raise MissingModel("the name model is missing")
    from huggingface_hub import hf_hub_download

    try:
        options: dict[str, Any] = {}
        # Older hub releases support only file-by-file progress.
        if progress and "tqdm_class" in inspect.signature(hf_hub_download).parameters:
            options["tqdm_class"] = progress
        path = Path(hf_hub_download(REPOSITORY, name, revision=REVISION,
                                    force_download=force, **options))
    except Exception as error:  # many kinds, depending on the version and the network
        raise DeidentifyError("the model that finds names could not be downloaded") from error
    return _checked(path, checksum)


def _checked(path: Path, checksum: str) -> Path:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    if digest.hexdigest() != checksum:
        raise DeidentifyError("the downloaded model for finding names is not the expected file")
    return path
