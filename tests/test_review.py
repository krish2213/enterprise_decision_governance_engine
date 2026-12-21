from edge.review import extract_json_block


def test_extract_json_block_strips_fences():
    assert extract_json_block('```json\n{"findings": []}\n```') == {"findings": []}
    assert extract_json_block('noise {"a": 1} tail') == {"a": 1}
    assert extract_json_block("no json here") is None
    assert extract_json_block("") is None
    assert extract_json_block("{broken") is None
