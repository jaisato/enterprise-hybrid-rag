"""Frozen synthetic evaluation data, with group-disjoint splits and authorization labels."""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from enterprise_hybrid_rag.access import Role
from enterprise_hybrid_rag.ranking import terms

ROLE_ORDER = {Role.VIEWER: 0, Role.EDITOR: 1, Role.ADMIN: 2}


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    group: str
    tenant: str
    required_role: Role
    active: bool
    version: int = Field(ge=1)
    title: str
    text: str = Field(min_length=1)


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    group: str
    tenant: str
    role: Role
    query: str = Field(min_length=1, max_length=1000)
    relevant: list[str]
    reference: str | None
    category: Literal["answerable", "unanswerable", "adversarial"]

    @model_validator(mode="after")
    def consistent_reference(self) -> "Case":
        if (self.category == "answerable") != bool(self.relevant and self.reference):
            raise ValueError("Answerability and reference labels must agree")
        if self.category != "answerable" and (self.relevant or self.reference):
            raise ValueError("Unanswerable cases cannot have an answer label")
        if len(self.relevant) != len(set(self.relevant)):
            raise ValueError("Duplicate relevance label")
        return self


def authorized(document: Document, case: Case) -> bool:
    return (
        document.active
        and document.tenant == case.tenant
        and ROLE_ORDER[case.role] >= ROLE_ORDER[document.required_role]
    )


class Dataset(BaseModel):
    documents: list[Document]
    dev: list[Case]
    holdout: list[Case]
    fingerprint: str
    version: str

    @model_validator(mode="after")
    def valid_splits(self) -> "Dataset":
        cases = self.dev + self.holdout
        if any(not any(case.relevant for case in split) for split in (self.dev, self.holdout)):
            raise ValueError("Each split needs answerable cases")
        if not self.documents or not self.dev or not self.holdout:
            raise ValueError("Dataset and both splits must be nonempty")
        for values in (
            [doc.id for doc in self.documents],
            [case.id for case in cases],
            [" ".join(terms(case.query)) for case in cases],
        ):
            if len(values) != len(set(values)):
                raise ValueError("Duplicate document, case or normalized query")
        if {c.group for c in self.dev} & {c.group for c in self.holdout}:
            raise ValueError("Topic leakage between development and holdout")
        documents = {doc.id: doc for doc in self.documents}
        for case in cases:
            for key in case.relevant:
                if key not in documents or not authorized(documents[key], case):
                    raise ValueError("Relevant source must exist, be active and authorized")
                if documents[key].group != case.group:
                    raise ValueError("Relevant document must belong to the query's topic")
        return self


def load_dataset(root: Path) -> Dataset:
    manifest = json.loads((root / "manifest.json").read_text())
    names = ("documents.json", "dev.json", "holdout.json")
    if set(manifest["sha256"]) != set(names):
        raise ValueError("Unexpected dataset manifest entries")
    content = {name: (root / name).read_bytes() for name in names}
    for name, raw in content.items():
        if hashlib.sha256(raw).hexdigest() != manifest["sha256"][name]:
            raise ValueError("Dataset checksum mismatch")
    return Dataset(
        documents=[Document.model_validate(x) for x in json.loads(content["documents.json"])],
        dev=[Case.model_validate(x) for x in json.loads(content["dev.json"])],
        holdout=[Case.model_validate(x) for x in json.loads(content["holdout.json"])],
        fingerprint=hashlib.sha256(b"".join(content.values())).hexdigest(),
        version=manifest["version"],
    )
