"""The STAC extensions pystac does not ship, or ships at an older version.

Each class only names the schema, so pystac adds it to `stac_extensions`. The fields are set
as plain values where they are mapped. Bump a version here.
"""

import pystac
from pystac.extensions.base import ExtensionManagementMixin
from pystac.extensions.datacube import DatacubeExtension


class AlternateAssets(ExtensionManagementMixin[pystac.Item | pystac.Collection]):
    """Declares the Alternate Assets extension, which pystac does not ship."""

    @classmethod
    def get_schema_uri(cls) -> str:
        return "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json"


class Contacts(ExtensionManagementMixin[pystac.Collection]):
    """Declares the Contacts extension, which pystac does not ship."""

    @classmethod
    def get_schema_uri(cls) -> str:
        return "https://stac-extensions.github.io/contacts/v0.1.1/schema.json"


class Datacube(DatacubeExtension):
    """pystac's datacube extension, declared as v2.3.0.

    pystac 1.16 pins v2.2.0, whose schema does not check `nodata` or `data_type` on variables.
    Drop this class once pystac declares v2.3.0 itself.
    """

    @classmethod
    def get_schema_uri(cls) -> str:
        return "https://stac-extensions.github.io/datacube/v2.3.0/schema.json"


class Processing(ExtensionManagementMixin[pystac.Collection]):
    """Declares the Processing extension, which pystac does not ship."""

    @classmethod
    def get_schema_uri(cls) -> str:
        return "https://stac-extensions.github.io/processing/v1.2.0/schema.json"


class Themes(ExtensionManagementMixin[pystac.Collection]):
    """Declares the Themes extension, which pystac does not ship."""

    @classmethod
    def get_schema_uri(cls) -> str:
        return "https://stac-extensions.github.io/themes/v1.0.0/schema.json"
