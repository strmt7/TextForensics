"""Optional, local CPU models for the R13 research protocol.

The forensic core does not import these dependencies. All fitted scores are
unqualified decision margins, never AI-authorship probabilities.
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from detection_power_protocol import file_digest

from textforensics.features import extract_features

STYLOMETRIC_FEATURES = (
    "mean_sentence_length",
    "sentence_length_cv",
    "paragraph_length_cv",
    "type_token_ratio",
    "hapax_ratio",
    "word_entropy",
    "transition_density",
    "cliche_density",
    "contraction_density",
    "punctuation_variety",
    "repeated_trigram_ratio",
    "repeated_sentence_start_ratio",
    "question_rate",
    "semicolon_rate",
    "parenthetical_rate",
)
BASE_CANDIDATES = ("word", "character", "stylometry", "representation")
FUSION_FEATURES = {
    "fusion": BASE_CANDIDATES,
    "fusion_without_representation": ("word", "character", "stylometry"),
    "fusion_without_stylometry": ("word", "character", "representation"),
    "fusion_without_lexical": ("stylometry", "representation"),
}


def window_starts(count: int, capacity: int, max_windows: int) -> tuple[int, ...]:
    """Choose deterministic, evenly spaced document-token windows.

    Args:
        count: Number of content tokens.
        capacity: Maximum content tokens per encoder window.
        max_windows: Maximum windows per document.

    Returns:
        Window start offsets, including both ends when multiple windows
        are needed. Documents fitting in one window start at zero.

    Raises:
        ValueError: A count or window setting is invalid.
    """
    if any(type(value) is not int or value <= 0 for value in (count, capacity, max_windows)):
        raise ValueError("Token count and window settings must be positive integers.")
    windows = min(max_windows, (count + capacity - 1) // capacity)
    if windows == 1:
        return (0,)
    return tuple(index * (count - capacity) // (windows - 1) for index in range(windows))


def covered_token_count(count: int, capacity: int, starts: Sequence[int]) -> int:
    """Count the union of selected source-token intervals without double counting."""
    covered, previous_end = 0, 0
    for start in starts:
        end = min(start + capacity, count)
        covered += max(0, end - max(start, previous_end))
        previous_end = max(previous_end, end)
    return covered


@dataclass(slots=True)
class RepresentationBatch:
    """Frozen document vectors and explicit token/window measurements."""

    vectors: Any
    tokens: list[int]
    covered_tokens: list[int]
    windows: int
    seconds: float


class FrozenEncoder:
    """Verified, quantized ONNX encoder using only the CPU execution provider."""

    def __init__(
        self,
        directory: Path,
        identity: dict[str, Any],
        *,
        content_tokens: int,
        max_windows: int,
        batch_windows: int,
        threads: int = 1,
    ) -> None:
        """Load pinned tokenizer and model bytes without network access.

        Args:
            directory: Local directory containing the model and tokenizer.
            identity: Expected immutable model revision and file digests.
            content_tokens: Maximum content tokens per window.
            max_windows: Maximum windows sampled per document.
            batch_windows: Number of windows per inference batch.
            threads: CPU execution threads.

        Raises:
            ValueError: Artifact identity or window configuration is invalid.
            ImportError: Optional research packages are not installed.
        """
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        if any(
            type(value) is not int or value <= 0
            for value in (content_tokens, max_windows, batch_windows, threads)
        ):
            raise ValueError("Window, batch and thread settings must be positive integers.")
        self.np = np
        self.capacity = content_tokens
        self.max_windows = max_windows
        self.batch_windows = batch_windows
        # The research candidate deliberately supports one documented encoder.
        expected_names = {"onnx/model_quint8_avx2.onnx", "tokenizer.json"}
        if set(identity["files"]) != expected_names:
            raise ValueError("Unexpected frozen-encoder artifact inventory.")
        for name, record in identity["files"].items():
            path = directory / Path(name).name
            if path.stat().st_size != record["size_bytes"] or file_digest(path) != record["sha256"]:
                raise ValueError(f"Encoder artifact differs from its pinned identity: {name}")
        os.environ["TOKENIZERS_PARALLELISM"] = "false"
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.cls = self.tokenizer.token_to_id("[CLS]")
        self.sep = self.tokenizer.token_to_id("[SEP]")
        self.pad = self.tokenizer.token_to_id("[PAD]")
        if any(value is None for value in (self.cls, self.sep, self.pad)):
            raise ValueError("Tokenizer does not expose the expected special tokens.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            str(directory / "model_quint8_avx2.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        if self.session.get_providers() != ["CPUExecutionProvider"]:
            raise ValueError("The research encoder must use only the CPU provider.")
        if {item.name for item in self.session.get_inputs()} != {
            "input_ids",
            "attention_mask",
            "token_type_ids",
        }:
            raise ValueError("Encoder input signature differs from the study.")
        outputs = self.session.get_outputs()
        if (
            len(outputs) != 1
            or outputs[0].name != "last_hidden_state"
            or outputs[0].shape[-1] != 384
        ):
            raise ValueError("Encoder output signature differs from the study.")

    def _infer(self, windows: list[list[int]]) -> Any:
        """Return unit-normalized means of content-token activations."""
        np = self.np
        width = max(map(len, windows)) + 2
        ids = np.full((len(windows), width), self.pad, dtype=np.int64)
        attention = np.zeros_like(ids)
        pooling = np.zeros_like(ids, dtype=np.float32)
        for row, content in enumerate(windows):
            actual = [self.cls, *content, self.sep]
            ids[row, : len(actual)] = actual
            attention[row, : len(actual)] = 1
            pooling[row, 1 : 1 + len(content)] = 1
        (states,) = self.session.run(
            ["last_hidden_state"],
            {
                "input_ids": ids,
                "attention_mask": attention,
                "token_type_ids": np.zeros_like(ids),
            },
        )
        means = (states * pooling[..., None]).sum(axis=1) / pooling.sum(axis=1)[:, None]
        norms = np.linalg.norm(means, axis=1)
        if not np.isfinite(means).all() or (norms <= 0).any():
            raise ValueError("Encoder returned an invalid document representation.")
        return means / norms[:, None]

    def embed(self, texts: Sequence[str]) -> RepresentationBatch:
        """Encode each document using fixed windows, without dropping endpoints.

        Args:
            texts: Non-empty documents, in their declared evaluation order.

        Returns:
            Document vectors of dimension 384 and actual token coverage,
            window counts, and CPU encoding wall time.

        Raises:
            ValueError: A document is empty, untokenizable or produces an
                invalid representation. An incomplete batch never produces
                a partial benchmark result.
        """
        if not texts:
            raise ValueError("At least one attempted document is required.")
        np = self.np
        started = time.perf_counter()
        sums = np.zeros((len(texts), 384), dtype=np.float64)
        windows_total = 0
        tokens: list[int] = []
        covered: list[int] = []
        for index, text in enumerate(texts):
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Every attempted document must contain text.")
            ids = self.tokenizer.encode(text, add_special_tokens=False).ids
            if not ids:
                raise ValueError("An attempted document produced no content tokens.")
            starts = window_starts(len(ids), self.capacity, self.max_windows)
            tokens.append(len(ids))
            covered.append(covered_token_count(len(ids), self.capacity, starts))
            windows = [ids[start : start + self.capacity] for start in starts]
            windows_total += len(windows)
            # Dynamic quantization can depend on a batch's other inputs.
            # Never combine windows belonging to different documents.
            for offset in range(0, len(windows), self.batch_windows):
                sums[index] += self._infer(windows[offset : offset + self.batch_windows]).sum(
                    axis=0, dtype=np.float64
                )
        norms = np.linalg.norm(sums, axis=1)
        if not np.isfinite(sums).all() or (norms <= 0).any():
            raise ValueError("Invalid pooled document representation.")
        vectors = (sums / norms[:, None]).astype(np.float32)
        return RepresentationBatch(
            vectors, tokens, covered, windows_total, time.perf_counter() - started
        )


def stylometry_matrix(texts: Sequence[str]) -> Any:
    """Extract a fixed numeric feature inventory without raw document counts."""
    import numpy as np

    result = []
    for text in texts:
        features = extract_features(text)
        result.append([features[name] for name in STYLOMETRIC_FEATURES])
    matrix = np.asarray(result, dtype=np.float64)
    if not np.isfinite(matrix).all():
        raise ValueError("A stylometric measurement is not finite.")
    return matrix


def dense_probe(C: float) -> Any:
    """Construct a standardized logistic decision-margin model."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    return make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=2000, random_state=0))


def fit_base_models(
    texts: list[str], labels: list[int], representations: Any, protocol: dict
) -> dict:
    """Fit the four predeclared candidate families using only the fit partition."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    models = {}
    for name, analyzer, grams in (("word", "word", (1, 2)), ("character", "char", (3, 5))):
        model = make_pipeline(
            TfidfVectorizer(
                analyzer=analyzer,
                ngram_range=grams,
                min_df=protocol["lexical_min_df"],
                max_features=protocol["lexical_max_features"],
                lowercase=True,
            ),
            LogisticRegression(C=protocol["logistic_C"], max_iter=2000, random_state=0),
        )
        model.fit(texts, labels)
        models[name] = model
    models["stylometry"] = dense_probe(protocol["logistic_C"]).fit(stylometry_matrix(texts), labels)
    models["representation"] = dense_probe(protocol["logistic_C"]).fit(representations, labels)
    return models


def base_margins(models: dict, texts: list[str], representations: Any) -> dict[str, Any]:
    """Evaluate each frozen candidate, returning finite raw decision margins."""
    import numpy as np

    inputs = {
        "word": texts,
        "character": texts,
        "stylometry": stylometry_matrix(texts),
        "representation": representations,
    }
    margins = {name: models[name].decision_function(inputs[name]) for name in BASE_CANDIDATES}
    if not all(np.isfinite(values).all() for values in margins.values()):
        raise ValueError("A candidate emitted a nonfinite margin.")
    return margins


def margin_matrix(margins: dict[str, Any], names: Sequence[str]) -> Any:
    """Stack named base observations in the predeclared feature order."""
    import numpy as np

    return np.column_stack([margins[name] for name in names])


def fit_fusion_models(margins: dict[str, Any], labels: list[int], C: float) -> dict:
    """Fit fusion and ablations on independent fusion-development observations."""
    return {
        name: dense_probe(C).fit(margin_matrix(margins, features), labels)
        for name, features in FUSION_FEATURES.items()
    }


def all_margins(models: dict, fusion: dict, texts: list[str], representations: Any) -> dict:
    """Apply the frozen base and fusion candidates without learning on these rows."""
    margins = base_margins(models, texts, representations)
    import numpy as np

    for name, features in FUSION_FEATURES.items():
        margins[name] = fusion[name].decision_function(margin_matrix(margins, features))
        if not np.isfinite(margins[name]).all():
            raise ValueError("A fusion candidate emitted a nonfinite margin.")
    return margins


def dense_weights(model: Any) -> dict[str, Any]:
    """Export a fitted standardized linear probe as transparent numeric JSON."""
    scaler = model.named_steps["standardscaler"]
    classifier = model.named_steps["logisticregression"]
    if list(classifier.classes_) != [0, 1]:
        raise ValueError("The probe must use human=0 and AI=1 labels.")
    return {
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "coefficients": classifier.coef_[0].tolist(),
        "intercept": float(classifier.intercept_[0]),
    }


def replay_dense_margins(weights: dict[str, Any], vectors: Any) -> Any:
    """Replay a numeric linear probe without deserializing executable model objects."""
    import numpy as np

    mean = np.asarray(weights["mean"], dtype=np.float64)
    scale = np.asarray(weights["scale"], dtype=np.float64)
    coefficients = np.asarray(weights["coefficients"], dtype=np.float64)
    intercept = weights["intercept"]
    if (
        mean.ndim != 1
        or scale.shape != mean.shape
        or coefficients.shape != mean.shape
        or not all(np.isfinite(array).all() for array in (mean, scale, coefficients))
        or (scale <= 0).any()
        or not math.isfinite(intercept)
    ):
        raise ValueError("Invalid numeric probe weights.")
    array = np.asarray(vectors, dtype=np.float64)
    if array.ndim != 2 or array.shape[1:] != mean.shape or not np.isfinite(array).all():
        raise ValueError("Invalid representation matrix.")
    result = ((array - mean) / scale) @ coefficients + intercept
    if not np.isfinite(result).all():
        raise ValueError("Numeric probe replay returned a nonfinite margin.")
    return result


def unit_centroid_distances(centroids: Any, vectors: Any) -> Any:
    """Return nearest fitted-centroid cosine distances as an OOD diagnostic."""
    import numpy as np

    return np.clip(1.0 - np.max(vectors @ centroids.T, axis=1), 0.0, 2.0)


def class_centroids(vectors: Any, labels: Sequence[int]) -> Any:
    """Fit unit centroids only from fit-partition representations."""
    import numpy as np

    labels_array = np.asarray(labels)
    means = np.stack([vectors[labels_array == label].mean(axis=0) for label in (0, 1)])
    norms = np.linalg.norm(means, axis=1)
    if not np.isfinite(means).all() or (norms <= 0).any():
        raise ValueError("Invalid class centroid.")
    return means / norms[:, None]
