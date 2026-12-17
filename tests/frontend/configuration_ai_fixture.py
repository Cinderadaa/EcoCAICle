"""Deterministic local-only AI fixture for the disposable browser test server."""
import json


def complete(*args, **kwargs):
    candidate = {"object_name_th": "กระดาษ", "waste_category": "paper", "material_subtype": "paper"}
    payload = {**candidate, "confidence": 0.95,
               "top_candidates": [{**candidate, "confidence": score} for score in (0.95, 0.5, 0.1)],
               "visible_object_detected": True, "visible_condition": "clean_dry",
               "medicine_remaining": "unknown", "wireless_earbud_case_type": "unknown",
               "resin_identification_code": "unknown", "has_food_scraps": False, "has_liquid": False,
               "classification_reason": "isolated_mock_paper"}
    return {"choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}, "finish_reason": "stop"}]}
