# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Policy management contracts; JSON is also suitable for future Protobuf Struct transport."""

import json
import math
from typing import Annotated, Any, Literal, Union
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from server.utils.timestamps import UtcDateTime

MAX_POLICY_BYTES = 16384
MAX_CONTEXT_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 16
MAX_JSON_NODES = 2048
MAX_SAFE_INTEGER = 9007199254740991
MAX_ASSIGNMENTS = 128
MAX_GROUPS = 128
MAX_GROUP_MEMBERS = 1024


def postgres_text(value):
    if "\x00" in value:
        raise ValueError("NUL is not supported in stored text")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Text must contain valid Unicode scalar values") from None
    return value


def validate_json(value, max_bytes=MAX_POLICY_BYTES):
    """Reject rounding, unsupported strings and unbounded JSON before storage."""
    pending = [(value, 0)]
    nodes = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if depth > MAX_JSON_DEPTH or nodes > MAX_JSON_NODES:
            raise ValueError("JSON exceeds the supported depth or node count")
        if item is None or isinstance(item, bool):
            continue
        if isinstance(item, str):
            postgres_text(item)
        elif isinstance(item, int):
            if abs(item) > MAX_SAFE_INTEGER:
                raise ValueError("JSON integers must be in the exact IEEE 754 safe range")
        elif isinstance(item, float):
            if not math.isfinite(item) or (item.is_integer() and abs(item) > MAX_SAFE_INTEGER):
                raise ValueError("JSON numbers must be finite and integers safely representable")
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
        elif isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ValueError("JSON object keys must be strings")
                postgres_text(key)
                pending.append((child, depth + 1))
        else:
            raise ValueError("Only JSON values are supported")
    if len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()) > max_bytes:
        raise ValueError(f"JSON representation exceeds {max_bytes} bytes")
    return value


SafeText = Annotated[str, AfterValidator(postgres_text)]
Name = Annotated[SafeText, Field(min_length=1, max_length=255)]
Description = Annotated[SafeText, Field(max_length=8192)]


def policy_description(value):
    # Python whitespace semantics are mirrored by CFN and the policy editor.
    if not value.strip():
        raise ValueError("Content to detect must contain a non-whitespace character")
    return value


PolicyDescription = Annotated[Description, AfterValidator(policy_description)]
AgentID = Annotated[SafeText, Field(min_length=1, max_length=255)]


class PolicyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"] = "1"
    name: Name
    description: PolicyDescription
    extensions: dict[str, Any] = Field(default_factory=dict)

    @field_validator("extensions", mode="before")
    @classmethod
    def valid_extensions(cls, value):
        return validate_json(value)

    @model_validator(mode="after")
    def bounded_definition(self):
        validate_json(self.model_dump())
        return self


class PolicyRead(PolicyWrite):
    id: str
    workspace_id: str | None = Field(json_schema_extra={"readOnly": True})
    readonly: bool = Field(json_schema_extra={"readOnly": True})
    created_at: UtcDateTime
    updated_at: UtcDateTime
    created_by: str
    updated_by: str

    @model_validator(mode="after")
    def bounded_definition(self):
        # The complete REST object, including server metadata, is the transport contract.
        validate_json(self.model_dump(mode="json"))
        return self


class PolicyList(BaseModel):
    policies: list[PolicyRead]
    total: int


class AnySelector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["any"]


class AgentSelector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["agent"]
    cf_agent_id: UUID


class GroupSelector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["group"]
    group_id: UUID


class MCPSelector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["mcp_server"]
    mcp_server_id: UUID


Selector = Annotated[Union[AnySelector, AgentSelector, GroupSelector, MCPSelector], Field(discriminator="type")]


class AgentPolicyGroupWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    description: Description = ""
    members: list[AgentID] = Field(default_factory=list, max_length=MAX_GROUP_MEMBERS)

    @field_validator("members")
    @classmethod
    def unique_members(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Group membership must not contain duplicate agent IDs")
        return value


class AgentPolicyGroupRead(AgentPolicyGroupWrite):
    id: str
    mas_id: str
    created_at: UtcDateTime
    updated_at: UtcDateTime
    created_by: str
    updated_by: str


class AgentPolicyGroupList(BaseModel):
    groups: list[AgentPolicyGroupRead]
    total: int


class PolicyAssignmentWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_id: UUID
    effect: Literal["allow", "deny"] | None = None
    protocol: Literal["a2a", "mcp"]
    source: Selector
    destination: Selector
    coverage: Literal["any", "request", "response"] = "any"
    enabled: StrictBool = True
    exception_to_assignment_id: UUID | None = None

    @model_validator(mode="after")
    def compatible_selectors(self):
        if self.exception_to_assignment_id is None and self.effect is None:
            raise ValueError("Root assignments require an allow or deny effect")
        if self.source.type == "mcp_server":
            raise ValueError("Source must be an agent, agent group or any")
        permitted = {"any", "agent", "group"} if self.protocol == "a2a" else {"any", "mcp_server"}
        if self.destination.type not in permitted:
            raise ValueError("Destination selector is incompatible with protocol")
        return self


class PolicyAssignmentRead(PolicyAssignmentWrite):
    effect: Literal["allow", "deny"]
    id: str
    mas_id: str
    created_at: UtcDateTime
    updated_at: UtcDateTime
    created_by: str
    updated_by: str


class PolicyAssignmentList(BaseModel):
    assignments: list[PolicyAssignmentRead]
    total: int


class PolicyContextRead(BaseModel):
    """Versioned enforcement snapshot; definitions retain their exact REST shape."""

    schema_version: Literal["1"] = "1"
    mas_id: str
    policies: list[PolicyRead] = Field(max_length=MAX_ASSIGNMENTS)
    groups: list[AgentPolicyGroupRead] = Field(max_length=MAX_GROUPS)
    assignments: list[PolicyAssignmentRead] = Field(max_length=MAX_ASSIGNMENTS)

    def encoded_size(self, reserve_policy_capacity=False):
        """Measure the compact UTF-8 JSON sent by the REST API.

        Writes reserve the full definition allowance for each distinct policy,
        so later policy edits cannot exhaust a MAS's context capacity.
        """
        value = self.model_dump(mode="json")
        reserved = 0
        if reserve_policy_capacity:
            count = len(value["policies"])
            value["policies"] = []
            reserved = count * MAX_POLICY_BYTES + max(0, count - 1)
        return len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()) + reserved


class PolicyErrorDetail(BaseModel):
    code: Literal[
        "invalid_policy_scope",
        "policy_conflict",
        "readonly_policy",
        "policy_in_use",
        "policy_configuration_in_use",
        "dangling_references",
    ]
    message: str
    references: list[dict[str, Any]] | None = None


class PolicyAPIError(BaseModel):
    detail: Union[PolicyErrorDetail, list[dict[str, Any]], str]
