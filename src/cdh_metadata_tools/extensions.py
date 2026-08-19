"""STAC extensions pystac does not ship, in pystac's own shape.

Each follows ``pystac.extensions.grid``: ``ext()`` to attach, ``apply()`` to
set fields. pystac then owns the ``stac_extensions`` entry, so declaring an
extension and populating it cannot drift apart.
"""

from __future__ import annotations

from typing import Any, Literal

import pystac
from pystac.extensions.base import ExtensionManagementMixin, PropertiesExtension

ALTERNATE_SCHEMA_URI = (
    "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json"
)
CONTACTS_SCHEMA_URI = "https://stac-extensions.github.io/contacts/v0.1.1/schema.json"
PROCESSING_SCHEMA_URI = (
    "https://stac-extensions.github.io/processing/v1.2.0/schema.json"
)
THEMES_SCHEMA_URI = "https://stac-extensions.github.io/themes/v1.0.0/schema.json"

ALTERNATE_PROP = "alternate"
CONTACTS_PROP = "contacts"
LINEAGE_PROP = "processing:lineage"
DATETIME_PROP = "processing:datetime"
SOFTWARE_PROP = "processing:software"
THEMES_PROP = "themes"


class AlternateAssetsExtension(
    PropertiesExtension,
    ExtensionManagementMixin[pystac.Item | pystac.Collection],
):
    """Alternate access paths for an Asset, keyed by a short name.

    >>> asset: pystac.Asset = ...
    >>> AlternateAssetsExtension.ext(asset, add_if_missing=True).apply({...})
    """

    name: Literal["alternate-assets"] = "alternate-assets"

    def __init__(self, asset: pystac.Asset):
        self.asset = asset
        self.properties = asset.extra_fields

    def __repr__(self) -> str:
        return f"<AlternateAssetsExtension href={self.asset.href}>"

    def apply(self, alternate: dict[str, dict[str, Any]]) -> None:
        """Set the alternate locations; each needs at least an ``href``."""
        self.alternate = alternate

    @property
    def alternate(self) -> dict[str, dict[str, Any]] | None:
        return self._get_property(ALTERNATE_PROP, dict[str, dict[str, Any]])

    @alternate.setter
    def alternate(self, v: dict[str, dict[str, Any]] | None) -> None:
        self._set_property(ALTERNATE_PROP, v)

    @classmethod
    def get_schema_uri(cls) -> str:
        return ALTERNATE_SCHEMA_URI

    @classmethod
    def ext(
        cls, obj: pystac.Asset, add_if_missing: bool = False
    ) -> AlternateAssetsExtension:
        if isinstance(obj, pystac.Asset):
            cls.ensure_owner_has_extension(obj, add_if_missing)
            return cls(obj)
        raise pystac.ExtensionTypeError(cls._ext_error_message(obj))


class ContactsExtension(
    PropertiesExtension,
    ExtensionManagementMixin[pystac.Item | pystac.Collection],
):
    """People and organisations, in the shape OGC Records also uses.

    Roles are free-form here, unlike the closed ``providers`` enum.
    """

    name: Literal["contacts"] = "contacts"

    def __init__(self, obj: pystac.Item | pystac.Collection):
        self.obj = obj
        self.properties = (
            obj.properties if isinstance(obj, pystac.Item) else obj.extra_fields
        )

    def __repr__(self) -> str:
        return f"<ContactsExtension id={self.obj.id}>"

    def apply(self, contacts: list[dict[str, Any]]) -> None:
        self.contacts = contacts

    @property
    def contacts(self) -> list[dict[str, Any]] | None:
        return self._get_property(CONTACTS_PROP, list[dict[str, Any]])

    @contacts.setter
    def contacts(self, v: list[dict[str, Any]] | None) -> None:
        self._set_property(CONTACTS_PROP, v)

    @classmethod
    def get_schema_uri(cls) -> str:
        return CONTACTS_SCHEMA_URI

    @classmethod
    def ext(
        cls, obj: pystac.Item | pystac.Collection, add_if_missing: bool = False
    ) -> ContactsExtension:
        if isinstance(obj, pystac.Item | pystac.Collection):
            cls.ensure_has_extension(obj, add_if_missing)
            return cls(obj)
        raise pystac.ExtensionTypeError(cls._ext_error_message(obj))


class ProcessingExtension(
    PropertiesExtension,
    ExtensionManagementMixin[pystac.Item | pystac.Collection],
):
    """Provenance for an Asset or Item.

    On a Collection the extension defines these on assets, on an Item in its
    properties - never on the Collection itself.
    """

    name: Literal["processing"] = "processing"

    def __init__(self, obj: pystac.Asset | pystac.Item):
        self.obj = obj
        self.properties = (
            obj.extra_fields if isinstance(obj, pystac.Asset) else obj.properties
        )

    def __repr__(self) -> str:
        return f"<ProcessingExtension {self.obj}>"

    def apply(
        self,
        lineage: str | None = None,
        datetime: str | None = None,
        software: dict[str, str] | None = None,
    ) -> None:
        self.lineage = lineage
        self.datetime = datetime
        self.software = software

    @property
    def lineage(self) -> str | None:
        return self._get_property(LINEAGE_PROP, str)

    @lineage.setter
    def lineage(self, v: str | None) -> None:
        self._set_property(LINEAGE_PROP, v)

    @property
    def datetime(self) -> str | None:
        return self._get_property(DATETIME_PROP, str)

    @datetime.setter
    def datetime(self, v: str | None) -> None:
        self._set_property(DATETIME_PROP, v)

    @property
    def software(self) -> dict[str, str] | None:
        return self._get_property(SOFTWARE_PROP, dict[str, str])

    @software.setter
    def software(self, v: dict[str, str] | None) -> None:
        self._set_property(SOFTWARE_PROP, v)

    @classmethod
    def get_schema_uri(cls) -> str:
        return PROCESSING_SCHEMA_URI

    @classmethod
    def ext(
        cls, obj: pystac.Asset | pystac.Item, add_if_missing: bool = False
    ) -> ProcessingExtension:
        if isinstance(obj, pystac.Asset):
            cls.ensure_owner_has_extension(obj, add_if_missing)
            return cls(obj)
        if isinstance(obj, pystac.Item):
            cls.ensure_has_extension(obj, add_if_missing)
            return cls(obj)
        raise pystac.ExtensionTypeError(cls._ext_error_message(obj))


class ThemesExtension(
    PropertiesExtension,
    ExtensionManagementMixin[pystac.Item | pystac.Collection],
):
    """Controlled-vocabulary concepts, grouped by scheme."""

    name: Literal["themes"] = "themes"

    def __init__(self, obj: pystac.Item | pystac.Collection):
        self.obj = obj
        self.properties = (
            obj.properties if isinstance(obj, pystac.Item) else obj.extra_fields
        )

    def __repr__(self) -> str:
        return f"<ThemesExtension id={self.obj.id}>"

    def apply(self, themes: list[dict[str, Any]]) -> None:
        self.themes = themes

    @property
    def themes(self) -> list[dict[str, Any]] | None:
        return self._get_property(THEMES_PROP, list[dict[str, Any]])

    @themes.setter
    def themes(self, v: list[dict[str, Any]] | None) -> None:
        self._set_property(THEMES_PROP, v)

    @classmethod
    def get_schema_uri(cls) -> str:
        return THEMES_SCHEMA_URI

    @classmethod
    def ext(
        cls, obj: pystac.Item | pystac.Collection, add_if_missing: bool = False
    ) -> ThemesExtension:
        if isinstance(obj, pystac.Item | pystac.Collection):
            cls.ensure_has_extension(obj, add_if_missing)
            return cls(obj)
        raise pystac.ExtensionTypeError(cls._ext_error_message(obj))
