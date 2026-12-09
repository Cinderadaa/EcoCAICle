"""Independent waste-category to physical-bin mapping service."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

try:  # Supports both ``python -m internal_api...`` and the Docker working dir.
    from .mapping_config import (
        LocationMappingConfig,
        configured_object_name_override,
        normalize_material_subtype,
        normalize_medicine_remaining,
        normalize_object_name_th,
        normalize_visible_condition,
        normalize_waste_category,
    )
except ImportError:  # pragma: no cover - exercised when running from internal_api/
    from mapping_config import (
        LocationMappingConfig,
        configured_object_name_override,
        normalize_material_subtype,
        normalize_medicine_remaining,
        normalize_object_name_th,
        normalize_visible_condition,
        normalize_waste_category,
    )


class LocationMismatchError(ValueError):
    """Raised when a request attempts to use another location's configuration."""


@dataclass(frozen=True)
class MappingDecision:
    bin_id: Optional[str]
    bin_number: Optional[int]
    bin_name: Optional[str]
    mapping_version: str
    classification_status: str
    mapping_fallback: bool
    mapping_reason: Optional[str] = None
    object_name_override_applied: bool = False
    mapping_rule_name: Optional[str] = None
    confidence_threshold_used: Optional[float] = None

    def to_dict(self) -> dict[str, object]:
        return {
            "bin_id": self.bin_id,
            "bin_number": self.bin_number,
            "bin_name": self.bin_name,
            "mapping_version": self.mapping_version,
            "classification_status": self.classification_status,
            "mapping_fallback": self.mapping_fallback,
            "mapping_reason": self.mapping_reason,
            "object_name_override_applied": self.object_name_override_applied,
            "mapping_rule_name": self.mapping_rule_name,
            "confidence_threshold_used": self.confidence_threshold_used,
        }


@dataclass(frozen=True)
class PreparationDecision:
    """Backend-authoritative recyclable preparation instructions."""

    required: bool
    reason: str
    version: Optional[str]
    signal: str
    signal_value: bool
    guidance_mode: str
    shared_disposal_destination: Optional[dict[str, object]]
    container_disposal: Optional[dict[str, object]]
    steps: list[dict[str, object]]
    limitation_th: Optional[str]
    has_food_scraps: bool = False
    has_liquid: bool = False
    action_required: Optional[str] = None
    instruction_th: Optional[str] = None

    def to_dict(self) -> dict[str, object]:
        return {
            "required": self.required,
            "reason": self.reason,
            "version": self.version,
            "signal": self.signal,
            "signal_value": self.signal_value,
            "guidance_mode": self.guidance_mode,
            "has_food_scraps": self.has_food_scraps,
            "hasFoodScraps": self.has_food_scraps,
            "has_liquid": self.has_liquid,
            "hasLiquid": self.has_liquid,
            "shared_disposal_destination": self.shared_disposal_destination,
            "container_disposal": self.container_disposal,
            "steps": self.steps,
            "limitation_th": self.limitation_th,
            "action_required": self.action_required,
            "instruction_th": self.instruction_th,
        }


def _coerce_confidence(value: object) -> Optional[float]:
    """Match the current parser's safe behavior for invalid confidence values."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric_value = float(value)
    if not math.isfinite(numeric_value):
        return None
    if not 0 <= numeric_value <= 1:
        return 0.0
    return numeric_value


class MappingService:
    """Resolve a classification against one validated, immutable location config."""

    def __init__(self, config: LocationMappingConfig):
        self.config = config

    def resolve(
        self,
        *,
        location_id: str,
        waste_category: object,
        confidence: object,
        object_name_th: object = None,
        material_subtype: object = None,
        visible_condition: object = None,
        has_food_scraps: Optional[bool] = None,
        has_liquid: Optional[bool] = None,
        medicine_remaining: object = "unknown",
        classification_reason: object = None,
        enforce_configured_rulebook: bool = False,
    ) -> MappingDecision:
        if location_id != self.config.location_id:
            raise LocationMismatchError(
                f"requested location {location_id!r} does not match configured "
                f"location {self.config.location_id!r}"
            )

        normalized_category = normalize_waste_category(waste_category)
        normalized_subtype = normalize_material_subtype(material_subtype)
        normalized_condition = normalize_visible_condition(visible_condition)
        normalized_medicine_remaining = normalize_medicine_remaining(medicine_remaining)
        normalized_classification_reason = (
            classification_reason.strip()
            if isinstance(classification_reason, str)
            else ""
        )
        if has_food_scraps is True or has_liquid is True:
            normalized_condition = "food_or_liquid_contaminated"
        normalized_confidence = _coerce_confidence(confidence)
        rulebook_rules = self.config.mapping_rulebook.get("ordered_rules", ())
        override = configured_object_name_override(object_name_th, self.config.object_name_overrides)
        if override:
            normalized_category = override["waste_category"]
            normalized_subtype = override["material_subtype"]
            meets_override_confidence = (
                normalized_confidence is not None
                and normalized_confidence >= override["minimum_confidence"]
            )
            if override["bypass_confidence_threshold"] or meets_override_confidence:
                bin_id = override["bin_id"]
                if (
                    normalized_confidence is None
                    or normalized_confidence < self.config.confidence_threshold
                ):
                    return self._low_confidence_local_override(
                        bin_id,
                        mapping_reason=override["mapping_reason"],
                    )
                return self._confirmed(
                    bin_id,
                    mapping_reason=override["mapping_reason"],
                    object_name_override_applied=True,
                )

        if normalized_classification_reason == "unsupported_product_in_transparent_packaging":
            return self._no_destination(
                "unknown",
                mapping_reason="unsupported_packaged_product",
            )

        for rule in self.config.mapping_rulebook.get("confidence_overrides", ()):
            if (
                normalized_category == rule["waste_category"]
                and normalized_subtype == rule["material_subtype"]
                and normalized_condition == rule["visible_condition"]
                and has_food_scraps is rule["has_food_scraps"]
                and has_liquid is rule["has_liquid"]
                and normalized_confidence is not None
                and normalized_confidence >= rule["minimum_confidence"]
                and normalized_confidence < self.config.confidence_threshold
            ):
                return self._confirmed(
                    rule["bin_id"],
                    mapping_reason=rule["mapping_reason"],
                    mapping_rule_name=rule["id"],
                    confidence_threshold_used=rule["minimum_confidence"],
                )

        confidence_threshold = self._confidence_threshold_for(
            normalized_category,
            normalized_subtype,
            normalized_condition,
        )
        if normalized_category == "unknown":
            if not enforce_configured_rulebook:
                return self._no_destination(
                    "unknown",
                    mapping_reason="incomplete_classification",
                )
            return self._bin_one_fallback(
                "low_confidence",
                mapping_reason="unclassified_visible_item_fallback",
            )
        if normalized_subtype == "unknown" and normalized_category in {
            "pet_bottle", "plastic", "paper", "glass", "metal"
        } and enforce_configured_rulebook:
            return self._bin_one_fallback(
                "low_confidence",
                mapping_reason="incomplete_material_classification",
            )
        if (
            normalized_confidence is None
            or normalized_confidence < confidence_threshold
        ):
            classification_status = "low_confidence"
        else:
            classification_status = "confirmed"

        if classification_status != "confirmed":
            reason = self._fallback_reason(
                rulebook_rules[-1] if rulebook_rules else {},
                classification_status=classification_status,
                visible_condition=normalized_condition,
            )
            if (
                enforce_configured_rulebook
                and classification_status == "low_confidence"
                and normalized_category in {
                    "general", "pet_bottle", "plastic", "paper", "glass", "metal", "fuel"
                }
            ):
                return self._bin_one_fallback(classification_status, mapping_reason=reason)
            return self._no_destination(classification_status, mapping_reason=reason)

        if enforce_configured_rulebook:
            allowed_categories = self._configured_categories_for_subtype(
                normalized_subtype,
                rulebook_rules,
            )
            is_generic_plastic_fallback = (
                self.config.location_id == "ICT-001"
                and normalized_category == "general"
                and normalized_condition != "clean_dry"
                and bool(allowed_categories.intersection({"plastic", "pet_bottle", "fuel"}))
            )
            if (
                allowed_categories
                and normalized_category not in allowed_categories
                and not is_generic_plastic_fallback
            ):
                return self._bin_one_fallback(
                    "confirmed",
                    mapping_reason="category_subtype_mismatch",
                )

        if (
            enforce_configured_rulebook
            and self.config.location_id == "ICT-001"
            and normalized_category in {"pet_bottle", "glass"}
            and normalized_subtype == normalized_category
            and normalized_condition == "unknown"
            and has_food_scraps is False
            and has_liquid is False
        ):
            bin_id = self.config.category_mapping.get(normalized_category)
            if bin_id is not None:
                return self._confirmed(
                    bin_id,
                    mapping_reason=f"{normalized_category}_no_liquid_or_food_scraps",
                )

        # Unclear cleanliness cannot qualify for recycling; route recognized
        # everyday materials to the configured general-waste bin.
        if (
            normalized_condition == "unknown"
            and normalized_category in {"pet_bottle", "plastic", "paper", "glass", "metal"}
            and not (
                enforce_configured_rulebook
                and self.config.location_id == "ICT-001"
                and normalized_category in {"pet_bottle", "plastic"}
            )
        ):
            if enforce_configured_rulebook:
                return self._bin_one_fallback(
                    classification_status,
                    mapping_reason="condition_assessment_unsupported",
                )
            return self._no_destination(
                "condition_unknown",
                mapping_reason="condition_assessment_unsupported",
            )

        # Default callers keep legacy behavior. Plan B opts into configured
        # subtype validation and preparation paths; ordered rules still decide
        # the exact destination, with configured fallback for unmatched items.
        has_configured_preparation_route = (
            enforce_configured_rulebook
            and normalized_condition == "food_or_liquid_contaminated"
            and self._has_preparation_path(
                normalized_category,
                has_food_scraps=has_food_scraps is True,
                has_liquid=has_liquid is True,
                visible_condition=normalized_condition,
            )
        )
        if (
            self.config.location_id == "ICT-001"
            and normalized_category in {"plastic", "pet_bottle"}
            and normalized_condition != "clean_dry"
            and not has_configured_preparation_route
        ):
            fallback_rule = rulebook_rules[-1] if rulebook_rules else {}
            reason = self._fallback_reason(
                fallback_rule,
                classification_status=classification_status,
                visible_condition=normalized_condition,
            )
            return self._bin_one_fallback(classification_status, mapping_reason=reason)

        if not rulebook_rules:
            # The legacy plastic category mapping is retained in configuration
            # for compatibility, but category alone cannot identify a plastic
            # subtype and must never route generic plastic to a physical bin.
            if normalized_category == "plastic":
                return self._bin_one_fallback(
                    classification_status,
                    mapping_reason="unsupported_material_fallback",
                )
            bin_id = self.config.category_mapping.get(normalized_category)
            if bin_id is None:
                return self._unavailable()
            return self._confirmed(bin_id, mapping_reason="legacy_category_mapping")

        normalized_name = normalize_object_name_th(object_name_th)
        for rule in rulebook_rules:
            rule_id = rule.get("id")
            if rule_id == "general_waste" and not enforce_configured_rulebook:
                continue
            if rule_id == "fallback":
                reason = self._fallback_reason(
                    rule,
                    classification_status=classification_status,
                    visible_condition=normalized_condition,
                )
                return self._fallback(rule["bin_id"], classification_status, mapping_reason=reason)

            categories = rule.get("waste_categories")
            if categories and normalized_category not in categories:
                continue
            medicine_states = rule.get("medicine_remaining_values")
            if medicine_states and normalized_medicine_remaining not in medicine_states:
                continue
            subtypes = rule.get("material_subtypes")
            if subtypes and normalized_subtype not in subtypes:
                continue

            if rule_id in {"medicine_blister_hazardous", "medicine_blister_empty"}:
                return self._confirmed(
                    rule["bin_id"],
                    mapping_reason=rule["mapping_reason"],
                    mapping_rule_name=rule_id,
                )

            if rule_id == "clean_recyclable_material":
                if normalized_condition not in rule.get("visible_conditions", ()):
                    continue
                subtype_bins = rule.get("material_subtype_bins", {})
                if normalized_subtype not in subtype_bins:
                    continue
                subtype_categories = rule.get("material_subtype_categories", {}).get(normalized_subtype, ())
                if normalized_category not in subtype_categories:
                    continue
                needs_preparation = normalized_condition == "food_or_liquid_contaminated"
                if needs_preparation and (
                    rule.get("requires_preparation_path_when_contaminated") is not True
                    or not self._has_preparation_path(
                        normalized_category,
                        has_food_scraps=has_food_scraps,
                        has_liquid=has_liquid,
                        visible_condition=normalized_condition,
                    )
                ):
                    continue
                reason = (
                    rule.get("preparation_mapping_reason") if needs_preparation
                    else rule["mapping_reason"]
                )
                return self._confirmed(subtype_bins[normalized_subtype], mapping_reason=reason)

            if rule_id == "rdf_fuel":
                if normalized_condition not in rule.get("visible_conditions", ()):
                    continue
                eligible_subtypes = rule.get("eligible_material_subtypes", ())
                eligible_names = rule.get("eligible_object_names_th", ())
                if normalized_subtype not in eligible_subtypes and normalized_name not in eligible_names:
                    continue
                needs_preparation = normalized_condition == "food_or_liquid_contaminated"
                if needs_preparation and (
                    not enforce_configured_rulebook
                    or rule.get("requires_preparation_path_when_contaminated") is not True
                    or normalized_subtype not in rule.get("preparation_material_subtypes", ())
                    or not self._has_preparation_path(
                        normalized_category,
                        has_food_scraps=has_food_scraps,
                        has_liquid=has_liquid,
                        visible_condition=normalized_condition,
                    )
                ):
                    continue
                reason = (
                    rule.get("preparation_mapping_reason") if needs_preparation
                    else rule.get("mapping_reason_by_material_subtype", {}).get(normalized_subtype, rule["mapping_reason"])
                )
                return self._confirmed(rule["bin_id"], mapping_reason=reason)

            else:
                return self._confirmed(rule["bin_id"], mapping_reason=rule["mapping_reason"])

        return self._bin_one_fallback(
            classification_status,
            mapping_reason=self._fallback_reason(
                rulebook_rules[-1],
                classification_status=classification_status,
                visible_condition=normalized_condition,
            ),
        )

    def _confidence_threshold_for(
        self,
        waste_category: str,
        material_subtype: str,
        visible_condition: str,
    ) -> float:
        """Return the global threshold unless an RDF rule narrowly lowers it.

        The per-subtype value applies only when the RDF rule itself would accept
        the item: plastic category, clean/dry condition, and a configured subtype.
        """
        for rule in self.config.mapping_rulebook.get("ordered_rules", ()):
            if rule.get("id") != "rdf_fuel":
                continue
            overrides = rule.get("minimum_confidence_by_material_subtype", {})
            if (
                material_subtype in overrides
                and waste_category in rule.get("waste_categories", ())
                and visible_condition == "clean_dry"
                and visible_condition in rule.get("visible_conditions", ())
            ):
                return overrides[material_subtype]
        return self.config.confidence_threshold

    def _configured_categories_for_subtype(
        self,
        material_subtype: str,
        rulebook_rules: Iterable[Mapping[str, Any]],
    ) -> set[str]:
        """Return configured waste categories that accept a specific subtype."""

        allowed_categories: set[str] = set()
        for rule in rulebook_rules:
            categories_by_subtype = rule.get("material_subtype_categories", {})
            explicit_categories = categories_by_subtype.get(material_subtype, ())
            if isinstance(explicit_categories, str):
                explicit_categories = (explicit_categories,)
            allowed_categories.update(
                category for category in explicit_categories if isinstance(category, str)
            )

            subtype_bins = rule.get("material_subtype_bins", {})
            configured_subtypes = set(rule.get("material_subtypes", ()))
            configured_subtypes.update(rule.get("eligible_material_subtypes", ()))
            configured_subtypes.update(subtype_bins.keys())
            if material_subtype in configured_subtypes and not explicit_categories:
                allowed_categories.update(
                    category for category in rule.get("waste_categories", ())
                    if isinstance(category, str)
                )
        return allowed_categories

    def _has_preparation_path(
        self,
        waste_category: str,
        *,
        has_food_scraps: bool,
        has_liquid: bool,
        visible_condition: str,
    ) -> bool:
        preparation = self.config.preparation
        trigger = preparation.get("trigger", {})
        return (
            preparation.get("enabled") is True
            and waste_category in trigger.get("waste_categories", ())
            and (
                has_food_scraps is True
                or has_liquid is True
                or visible_condition == "food_or_liquid_contaminated"
            )
        )

    @staticmethod
    def _fallback_reason(
        rule: object,
        *,
        classification_status: str,
        visible_condition: str,
    ) -> str:
        reasons = rule.get("mapping_reasons", {}) if hasattr(rule, "get") else {}
        if classification_status == "unknown":
            return reasons.get("unknown", "unknown_category_fallback")
        if classification_status == "low_confidence":
            return reasons.get("low_confidence", "low_confidence_fallback")
        if visible_condition == "food_or_liquid_contaminated":
            return reasons.get("contaminated", "contaminated_without_preparation_fallback")
        if visible_condition == "unknown":
            return reasons.get("unknown_condition", "unknown_cleanliness_fallback")
        return reasons.get("default", rule.get("mapping_reason", "unsupported_material_fallback"))

    def resolve_preparation(
        self,
        *,
        location_id: str,
        waste_category: object,
        has_food_scraps: bool,
        has_liquid: bool = False,
        visible_condition: object = None,
        mapping_decision: MappingDecision,
        include_recyclable_rescan_action: bool = False,
    ) -> PreparationDecision:
        """Resolve the configured recyclable preparation and rescan flow.

        A preparation flow is emitted only when the location has enabled the
        rule, the category is explicitly configured, and the item has a
        confirmed rulebook destination. This prevents a fallback or missing
        mapping from being presented as a confirmed destination.
        """

        if location_id != self.config.location_id:
            raise LocationMismatchError(
                f"requested location {location_id!r} does not match configured "
                f"location {self.config.location_id!r}"
            )

        preparation = self.config.preparation
        version = preparation.get("version")
        signal = preparation.get("signal", "has_food_scraps")
        visible_condition = normalize_visible_condition(visible_condition)
        preparation_required = (
            has_food_scraps or has_liquid or
            visible_condition == "food_or_liquid_contaminated"
        )
        base_kwargs = {
            "version": version if isinstance(version, str) else None,
            "signal": signal if isinstance(signal, str) else "has_food_scraps",
            "signal_value": preparation_required,
            "guidance_mode": "recyclable_prepare_and_rescan",
            "has_food_scraps": has_food_scraps,
            "has_liquid": has_liquid,
        }

        if preparation.get("enabled") is not True:
            return PreparationDecision(
                required=False,
                reason="disabled",
                shared_disposal_destination=None,
                container_disposal=None,
                steps=[],
                limitation_th=None,
                **base_kwargs,
            )

        if not preparation_required:
            return PreparationDecision(
                required=False,
                reason="signal_not_present",
                shared_disposal_destination=None,
                container_disposal=None,
                steps=[],
                limitation_th=None,
                **base_kwargs,
            )

        trigger = preparation.get("trigger", {})
        categories = trigger.get("waste_categories", ())
        normalized_category = normalize_waste_category(waste_category)
        if normalized_category not in categories:
            return PreparationDecision(
                required=False,
                reason="category_not_configured",
                shared_disposal_destination=None,
                container_disposal=None,
                steps=[],
                limitation_th=None,
                **base_kwargs,
            )

        if mapping_decision.classification_status != "confirmed" or mapping_decision.mapping_fallback:
            return PreparationDecision(
                required=False,
                reason="mapping_not_confirmed",
                shared_disposal_destination=None,
                container_disposal=None,
                steps=[],
                limitation_th=None,
                **base_kwargs,
            )

        destination = preparation.get("shared_disposal_destination")
        if not isinstance(destination, dict) and not hasattr(destination, "get"):
            return PreparationDecision(
                required=False,
                reason="destination_unavailable",
                shared_disposal_destination=None,
                container_disposal=None,
                steps=[],
                limitation_th=None,
                **base_kwargs,
            )

        shared_destination = {
            "destination_id": destination.get("destination_id"),
            "type": "designated_disposal_point",
            "label_th": destination.get("label_th"),
            # Null is explicit in the API contract: this point is not a bin.
            "bin_id": None,
            "bin_number": None,
            "bin_name": None,
        }
        container_disposal = {
            "type": "mapped_bin",
            "bin_id": mapping_decision.bin_id,
            "bin_number": mapping_decision.bin_number,
            "bin_name": mapping_decision.bin_name,
            "mapping_version": mapping_decision.mapping_version,
        }

        steps: list[dict[str, object]] = []
        for raw_step in preparation.get("steps", ()):
            step = {
                "step": raw_step.get("step"),
                "action_th": raw_step.get("action_th"),
                "instruction_th": raw_step.get("instruction_th"),
                "icon": raw_step.get("icon"),
            }
            if raw_step.get("destination_ref") == "shared_disposal_destination":
                step["destination"] = dict(shared_destination)
            else:
                step["destination"] = dict(container_disposal)
            steps.append(step)

        action_required = None
        instruction_th = None
        if include_recyclable_rescan_action:
            liquid_only_container = (
                normalized_category in {"pet_bottle", "glass"}
                and has_liquid is True
                and has_food_scraps is False
            )
            action_required = "empty_container" if liquid_only_container else "prepare_and_rescan"
            instruction_th = (
                "กรุณาเทน้ำออกก่อน แล้วสแกนอีกครั้ง"
                if liquid_only_container
                else "กรุณาล้างสิ่งปนเปื้อน เทน้ำออก และผึ่งให้แห้ง แล้วสแกนอีกครั้ง"
            )
            steps = [
                {
                    "step": 1,
                    "action_th": "เทน้ำออก" if liquid_only_container else "ล้าง เทน้ำ และผึ่งให้แห้ง",
                    "instruction_th": instruction_th,
                    "icon": steps[0].get("icon") if steps else None,
                    "destination": dict(shared_destination),
                },
                {
                    "step": 2,
                    "action_th": "สแกนอีกครั้ง",
                    "instruction_th": "สแกนอีกครั้งก่อนทิ้ง",
                    "icon": None,
                    "destination": dict(container_disposal),
                },
            ]

        return PreparationDecision(
            required=True,
            reason="combined_food_liquid_signal",
            shared_disposal_destination=shared_destination,
            container_disposal=container_disposal,
            steps=steps,
            limitation_th=(
                "สัญญาณนี้รวมเศษอาหาร ของเหลว ไขมัน หรือการปนเปื้อน "
                "ระบบจึงยังแยกชนิดของสิ่งที่ต้องเททิ้งไม่ได้"
            ),
            action_required=action_required,
            instruction_th=instruction_th,
            **base_kwargs,
        )

    def _confirmed(
        self,
        bin_id: str,
        *,
        mapping_reason: str,
        object_name_override_applied: bool = False,
        mapping_rule_name: Optional[str] = None,
        confidence_threshold_used: Optional[float] = None,
    ) -> MappingDecision:
        bin_definition = self.config.bins[bin_id]
        return MappingDecision(
            bin_id=bin_definition.bin_id,
            bin_number=bin_definition.bin_number,
            bin_name=bin_definition.bin_name,
            mapping_version=self.config.mapping_version,
            classification_status="confirmed",
            mapping_fallback=False,
            mapping_reason=mapping_reason,
            object_name_override_applied=object_name_override_applied,
            mapping_rule_name=mapping_rule_name,
            confidence_threshold_used=confidence_threshold_used,
        )

    def _fallback(
        self,
        bin_id: str,
        classification_status: str,
        *,
        mapping_reason: str,
    ) -> MappingDecision:
        bin_definition = self.config.bins[bin_id]
        return MappingDecision(
            bin_id=bin_definition.bin_id,
            bin_number=bin_definition.bin_number,
            bin_name=bin_definition.bin_name,
            mapping_version=self.config.mapping_version,
            classification_status=classification_status,
            mapping_fallback=True,
            mapping_reason=mapping_reason,
        )

    def _low_confidence_local_override(self, bin_id: str, *, mapping_reason: str) -> MappingDecision:
        bin_definition = self.config.bins[bin_id]
        return MappingDecision(
            bin_id=bin_definition.bin_id,
            bin_number=bin_definition.bin_number,
            bin_name=bin_definition.bin_name,
            mapping_version=self.config.mapping_version,
            classification_status="low_confidence",
            mapping_fallback=False,
            mapping_reason=mapping_reason,
            object_name_override_applied=True,
        )

    def _unavailable(self) -> MappingDecision:
        return self._no_destination(
            "unavailable",
            mapping_reason="no_configured_category_mapping",
        )

    def _no_destination(self, classification_status: str, *, mapping_reason: str) -> MappingDecision:
        return MappingDecision(
            bin_id=None,
            bin_number=None,
            bin_name=None,
            mapping_version=self.config.mapping_version,
            classification_status=classification_status,
            mapping_fallback=False,
            mapping_reason=mapping_reason,
        )

    def _bin_one_fallback(
        self,
        classification_status: str,
        *,
        mapping_reason: str,
    ) -> MappingDecision:
        bin_one_id = next(
            (item.bin_id for item in self.config.bins.values() if item.bin_number == 1 and item.enabled),
            None,
        )
        if bin_one_id is not None:
            return self._fallback(bin_one_id, classification_status, mapping_reason=mapping_reason)
        return MappingDecision(
            bin_id=None,
            bin_number=None,
            bin_name=None,
            mapping_version=self.config.mapping_version,
            classification_status=classification_status,
            mapping_fallback=False,
            mapping_reason=mapping_reason,
        )
