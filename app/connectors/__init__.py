"""Connector packages live here — one folder per EHR.

Nothing in this file lists them. `core.registry.discover()` walks this
directory at startup and imports whatever it finds, so adding an EHR means
adding a folder and removing one means deleting a folder.

To add a vendor:

    app/connectors/<name>/__init__.py

        from app.core.registry import register
        from app.connectors.fhir import FhirConnector

        @register
        class Whatever(FhirConnector):
            ehr = "<name>"          # must equal the folder name
            display_name = "Whatever Health"

Override only the methods the vendor actually supports. Capabilities are
derived from what you override — there is no list to maintain.
"""
