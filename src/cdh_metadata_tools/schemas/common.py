"""Mappings both output formats share.

STAC and OGC API - Records agree on more than they differ: contacts, themes,
citations and provenance links are the same shapes in both. They live here so
neither encoder has to import the other's internals.
"""

from __future__ import annotations

import warnings
from typing import Any

from cdh_metadata_tools.model import CDHRecord, Contact, DataAsset

VOCAB_BASE = "https://cgiar-climate-data-hub.github.io/cdh-metadata-standard/vocab"
DOMAIN_SCHEME = f"{VOCAB_BASE}/domain.json"
COMMODITY_SCHEME = f"{VOCAB_BASE}/commodity.json"


def compact(d: dict[str, Any]) -> dict[str, Any]:
    """Drop keys whose value is empty."""
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def keyword_term(kw: Any) -> str:
    return kw.get("term", "") if isinstance(kw, dict) else str(kw)


# -- citation -------------------------------------------------------------
def citation_string(citation: Any) -> str:
    """A structured citation as the one string STAC's sci extension takes.

    Takes the record's own citation or a ``related_publications[]`` entry's,
    which are the same shape.
    """
    if not citation:
        return ""
    c = citation if isinstance(citation, dict) else citation.model_dump()
    parts = [
        ", ".join(c.get("authors") or []),
        f"({c['date']})" if c.get("date") else "",
        c.get("title") or "",
        c.get("publisher") or "",
    ]
    return ". ".join(p for p in parts if p)


def doi(record: CDHRecord) -> str | None:
    return record.doi


def doi_url(value: str) -> str:
    return value if value.startswith("http") else f"https://doi.org/{value}"


# -- contacts / themes ----------------------------------------------------
def build_contacts(contacts: list[Contact]) -> list[dict[str, Any]]:
    """CDH ``contact[]`` -> the contact object both formats use.

    OGC requires ``type`` on a contact link and STAC's Contacts extension
    requires ``rel``, so both are always set.
    """
    return [
        entry
        for c in contacts
        if (
            entry := compact(
                {
                    "name": c.name or c.organization,
                    "organization": c.organization,
                    "emails": [{"value": c.email}] if c.email else [],
                    "links": [{"rel": "about", "href": c.url, "type": "text/html"}]
                    if c.url
                    else [],
                    "roles": c.roles,
                }
            )
        )
    ]


def build_themes(record: CDHRecord) -> list[dict[str, Any]]:
    """``cdh.domain``, ``commodities`` and linked keywords, grouped by scheme.

    Encoder output only: ``themes`` is derived, never authored.
    """
    themes = []
    if record.cdh and record.cdh.domain:
        themes.append(
            {
                "scheme": DOMAIN_SCHEME,
                "concepts": [{"id": d} for d in record.cdh.domain],
            }
        )
    if record.commodities:
        themes.append(
            {
                "scheme": COMMODITY_SCHEME,
                "concepts": [{"id": c} for c in record.commodities],
            }
        )

    by_scheme: dict[str, list[dict[str, str]]] = {}
    for kw in record.keywords:
        if (
            isinstance(kw, dict)
            and kw.get("scheme")
            and (concept := kw.get("uri") or kw.get("term"))
        ):
            by_scheme.setdefault(kw["scheme"], []).append({"id": concept})
    themes.extend(
        {"scheme": scheme, "concepts": concepts}
        for scheme, concepts in by_scheme.items()
    )
    return themes


# -- links ----------------------------------------------------------------
def describedby_links(record: CDHRecord) -> list[dict[str, Any]]:
    """``rel=describedby`` for sidecar assets.

    Long class lists are carried as ``additional_assets`` with ``describedby``
    in their roles; each yields a followable link.
    """
    return [
        compact(
            {
                "rel": "describedby",
                "href": a.locations[0].url,
                "type": a.media_type,
                "title": a.name,
            }
        )
        for a in record.additional_assets
        if "describedby" in a.roles and a.locations
    ]


def predecessor_link(record: CDHRecord) -> dict[str, Any] | None:
    """``previous_version`` is an id, so it is a link only when it is a URL.

    Neither output has a field for the id form: STAC says predecessor with the
    Version extension's link, and the CDH STAC extension rejects any
    ``cgiar-cdh:`` field it does not define. A bare id needs a catalog to
    resolve against (ROADMAP 11), so until then it is dropped with a warning
    rather than invented into a field nothing reads.
    """
    prev = record.previous_version
    if not prev:
        return None
    if prev.startswith(("http://", "https://")):
        return {"rel": "predecessor-version", "href": prev}
    warnings.warn(
        f"previous_version {prev!r} is an id, not a URL, so it cannot become a "
        "predecessor-version link and is dropped; give a URL to keep it",
        stacklevel=2,
    )
    return None


def processing_chain(record: CDHRecord, *entries: DataAsset) -> list[dict[str, Any]]:
    """``source`` followed by the steps these assets reference, in order."""
    by_id = {s.get("id"): s for s in record.processing}
    ids = dict.fromkeys(["source", *(s for e in entries for s in e.processing_steps)])
    return [by_id[i] for i in ids if i in by_id]


def processing_links(record: CDHRecord, *entries: DataAsset) -> list[dict[str, Any]]:
    """code.url -> rel=processing-expression; derived_from -> rel=derived_from.

    Without ``entries`` this is the whole record's provenance; with them it is
    only the chain those assets reference.
    """
    steps = processing_chain(record, *entries) if entries else record.processing
    source = next((s for s in steps if s.get("id") == "source"), None)
    return [
        compact(
            {
                "rel": "processing-expression",
                "href": code["url"],
                "cgiar-cdh:code_version": code.get("version"),
            }
        )
        for step in steps
        if (code := step.get("code") or {}).get("url")
    ] + [
        compact({"rel": "derived_from", "href": d["url"], "title": d.get("title")})
        for d in (source or {}).get("derived_from", [])
        if d.get("url")
    ]
