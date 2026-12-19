"""Skill loader: SKILL.md (frontmatter + procedure) plus its reference files."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    version: str
    allowed_tools: tuple[str, ...]
    instructions: str
    references: dict[str, str]
    path: Path

    def system_prompt(self) -> str:
        """Instructions plus the thresholds reference. The knowledge base stays out:
        the agent reads it through `buscar_base_conocimiento` only when needed."""
        parts = [self.instructions.strip()]
        if "umbrales.md" in self.references:
            parts.append(self.references["umbrales.md"].strip())
        return "\n\n".join(parts)


def load_skill(skill_dir: Path) -> Skill:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    match = FRONTMATTER.match(text)
    if not match:
        raise ValueError(f"{skill_dir}/SKILL.md no tiene frontmatter YAML")
    meta = yaml.safe_load(match.group(1)) or {}
    for key in ("name", "description", "allowed_tools"):
        if not meta.get(key):
            raise ValueError(f"SKILL.md: falta `{key}` en el frontmatter")
    references = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted((skill_dir / "references").glob("*.md"))
    }
    return Skill(
        name=meta["name"],
        description=meta["description"],
        version=str(meta.get("version", "0")),
        allowed_tools=tuple(meta["allowed_tools"]),
        instructions=match.group(2),
        references=references,
        path=skill_dir,
    )


def search_knowledge(skill: Skill, query: str, top_k: int = 2) -> list[dict]:
    """Lexical search over `references/base_conocimiento.md`, one hit per `##` section."""
    doc = skill.references.get("base_conocimiento.md", "")
    sections = re.findall(r"^## (.+?)\n([\s\S]*?)(?=^## |\Z)", doc, re.M)
    terms = {t for t in re.findall(r"[a-záéíóúñ0-9]{4,}", query.lower())}
    ranked = []
    for heading, body in sections:
        h, b = heading.lower(), body.lower()
        score = sum(3 for t in terms if t in h) + sum(1 for t in terms if t in b)
        if score > 0:
            ranked.append({"seccion": heading.strip(), "contenido": body.strip(), "score": score})
    ranked.sort(key=lambda row: row["score"], reverse=True)
    return ranked[:top_k]
