"""eClinicalWorks connector.

    connector.py   operations — what the bridge can do, and how each is wired
    api.py         endpoints  — vendor paths, parameters, auth handling
    mapping.py     shapes     — eCW's deviations from plain FHIR R4

The bulk of the FHIR mapping is shared in `connectors/fhir.py`; only eCW's own
quirks live here.

Protocol summary:
    auth   OAuth2 client_credentials via **SMART Backend Services**: a JWT
           client assertion signed RS384 with the app's private key. There is
           no client secret — the vendor holds the public key.
    base   https://staging-fhir.ecwcloud.com/fhir/r4   (sandbox)
    paths  practice-scoped: /{practice_id}/Patient[/{id}]
    data   FHIR R4, ISO dates, standard value sets

This module only re-exports, so importing the package registers the connector.
"""
from .connector import ECWConnector

__all__ = ["ECWConnector"]
