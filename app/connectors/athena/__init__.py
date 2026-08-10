"""athenahealth connector.

    connector.py   operations — what the bridge can do, and how each is wired
    api.py         endpoints  — vendor paths, parameters, auth handling
    mapping.py     shapes     — vendor JSON <-> canonical, and format quirks

Transport (pooling, timeouts, retries, circuit breaker, deadlines) is shared and
lives in `core/http.py`. Endpoint URLs are vendor facts and live in
`core/constants.py`. Neither is re-implemented here.

Protocol summary:
    auth   OAuth2 client_credentials, credentials in an HTTP **Basic** header
           (not the form body). scope: athena/service/Athenanet.MDP.*
    base   https://api.preview.platform.athenahealth.com   (sandbox)
    paths  practice-scoped: /v1/{practiceid}/...

This module only re-exports, so importing the package registers the connector.
"""
from .connector import AthenaConnector

__all__ = ["AthenaConnector"]
