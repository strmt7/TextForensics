import json

import pytest

from textforensics._bounded_json import bounded_json_loads
from textforensics.probe_metrics import MAX_JSON_DEPTH


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-32"])
def test_bounded_json_preserves_the_decoder_encoding_and_string_semantics(encoding):
    document = json.dumps({"text": 'A literal quote " followed by { ['})
    assert bounded_json_loads(document.encode(encoding)) == json.loads(document)


def test_bounded_json_rejects_the_first_unsupported_depth():
    document = "[" * MAX_JSON_DEPTH + "null" + "]" * MAX_JSON_DEPTH
    assert bounded_json_loads(document) == json.loads(document)
    with pytest.raises(json.JSONDecodeError, match="JSON nesting depth") as error:
        bounded_json_loads(("[" + document + "]").encode("utf-16"))
    assert error.value.doc == ""
